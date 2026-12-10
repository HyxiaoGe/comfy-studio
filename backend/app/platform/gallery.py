from __future__ import annotations

import io
import json
import re
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query, Response
from PIL import Image, ImageOps
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import get_current_user
from app.core.config import get_settings
from app.core.database import get_db
from app.core.egress_guard import (
    EgressBlockedError,
    assert_url_allowed_for_mode,
    is_private_or_internal_host,
)
from app.core.models import User
from app.platform.media import create_image_asset_from_bytes, serialize_media_asset
from app.platform.schemas import (
    GalleryOnlineImportRequest,
    GalleryPresetImportRequest,
    GalleryPresetItem,
    MediaAssetRead,
    OnlineGalleryItem,
    OnlineGallerySearchResponse,
)
from app.platform.settings import get_runtime_settings

router = APIRouter(prefix="/gallery", tags=["platform-gallery"])

GALLERY_ASSETS_DIR = Path(__file__).resolve().parents[1] / "assets" / "gallery"
CATALOG_PATH = GALLERY_ASSETS_DIR / "catalog.json"

MAX_REMOTE_IMAGE_BYTES = 15 * 1024 * 1024
MAX_IMPORT_LONG_EDGE = 1600

ALLOWED_GALLERY_HOSTS = (
    "api.openverse.org",
    "cdn.stocksnap.io",
    "images.rawpixel.com",
    "live.staticflickr.com",
    "upload.wikimedia.org",
    "images.pexels.com",
    "cdn.pixabay.com",
    "images.unsplash.com",
)

# Chinese -> English keyword mapping so Chinese portrait searches work seamlessly on CC0 indexes
_ZH_KEYWORD_MAP: tuple[tuple[str, str], ...] = (
    ("东亚", "east asian"),
    ("亚洲", "asian"),
    ("中国", "chinese"),
    ("欧美", "european"),
    ("西方", "western"),
    ("金发", "blonde"),
    ("女生", "woman"),
    ("女孩", "young woman"),
    ("美女", "woman"),
    ("女性", "woman"),
    ("女士", "woman"),
    ("女模", "female model"),
    ("女", "woman"),
    ("男生", "young man"),
    ("男孩", "young man"),
    ("帅哥", "man"),
    ("男性", "man"),
    ("男士", "man"),
    ("男模", "male model"),
    ("男", "man"),
    ("商务", "business"),
    ("职场", "business office"),
    ("西装", "suit"),
    ("正装", "formal suit"),
    ("街头", "street"),
    ("街拍", "street fashion"),
    ("时尚", "fashion"),
    ("穿搭", "fashion outfit"),
    ("咖啡馆", "cafe"),
    ("咖啡", "coffee cafe"),
    ("书店", "bookstore"),
    ("眼镜", "glasses"),
    ("户外", "outdoor"),
    ("阳光", "sunlight"),
    ("自然光", "natural light"),
    ("微笑", "smiling"),
    ("笑容", "smiling"),
    ("复古", "vintage"),
    ("胶片", "film"),
    ("日常", "lifestyle"),
    ("正脸", "frontal headshot"),
    ("特写", "close up"),
    ("头像", "headshot"),
    ("肖像", "portrait"),
    ("写真", "portrait"),
    ("人像", "portrait"),
    ("模特", "model portrait"),
)


def _load_preset_catalog() -> list[dict[str, Any]]:
    if not CATALOG_PATH.exists():
        return []
    raw = json.loads(CATALOG_PATH.read_text(encoding="utf-8"))
    return raw if isinstance(raw, list) else []


def translate_portrait_query(raw_query: str) -> str:
    q = (raw_query or "").strip()
    if not q:
        return "woman portrait"

    translated = q
    for zh, en in _ZH_KEYWORD_MAP:
        if zh in translated:
            translated = translated.replace(zh, f" {en} ")

    # Remove remaining non-ASCII punctuation/characters if already mapped
    cleaned = re.sub(r"[^\x20-\x7E]+", " ", translated)
    tokens = [t for t in cleaned.lower().split() if t]
    if not tokens:
        tokens = ["portrait"]

    person_hints = {"portrait", "headshot", "face", "woman", "man", "person", "model", "girl", "boy"}
    if not any(t in person_hints for t in tokens):
        tokens.append("portrait")
    elif "portrait" not in tokens and "headshot" not in tokens:
        tokens.append("portrait")

    # Deduplicate while preserving order
    deduped: list[str] = []
    for t in tokens:
        if t not in deduped:
            deduped.append(t)
    return " ".join(deduped[:6])


def validate_allowed_gallery_url(url: str, network_mode: str) -> None:
    assert_url_allowed_for_mode(url, network_mode)
    parsed = urlparse(url)
    if parsed.scheme != "https":
        raise HTTPException(status_code=400, detail="在线免版权图库仅允许导入 HTTPS 安全链接")
    host = (parsed.hostname or "").strip().lower()
    if not host or is_private_or_internal_host(host):
        raise HTTPException(status_code=400, detail="禁止通过在线图库接口访问内网或本地地址")
    if not any(host == allowed or host.endswith(f".{allowed}") for allowed in ALLOWED_GALLERY_HOSTS):
        raise HTTPException(
            status_code=400,
            detail=f"图片来源域名 '{host}' 不在受信任的免版权图库白名单内",
        )


def _normalize_remote_stock_image(raw_bytes: bytes) -> bytes:
    with Image.open(io.BytesIO(raw_bytes)) as img:
        rgb = ImageOps.exif_transpose(img).convert("RGB")
        w, h = rgb.size
        if w < 120 or h < 120:
            raise ValueError("图片分辨率过低，无法用于换脸")
        long_edge = max(w, h)
        if long_edge > MAX_IMPORT_LONG_EDGE:
            scale = MAX_IMPORT_LONG_EDGE / float(long_edge)
            rgb = rgb.resize(
                (max(1, int(w * scale)), max(1, int(h * scale))),
                Image.Resampling.LANCZOS,
            )
        buf = io.BytesIO()
        rgb.save(buf, format="JPEG", quality=92, optimize=True)
        return buf.getvalue()


@router.get("/presets", response_model=list[GalleryPresetItem])
async def list_gallery_presets() -> list[GalleryPresetItem]:
    items = _load_preset_catalog()
    return [
        GalleryPresetItem(
            id=item["id"],
            title=item["title"],
            subtitle=item.get("subtitle", ""),
            role=item.get("role", "source"),
            gender=item.get("gender", ""),
            tags=item.get("tags", []),
            width=int(item.get("width", 752)),
            height=int(item.get("height", 928)),
            license_label=item.get("license_label", "AI 合成虚拟人像 · CC0 免版权/免肖像权"),
            preview_url=f"/api/v1/platform/gallery/presets/{item['id']}/image",
        )
        for item in items
    ]


@router.get("/presets/{preset_id}/image")
async def get_gallery_preset_image(preset_id: str) -> Response:
    catalog = {item["id"]: item for item in _load_preset_catalog()}
    entry = catalog.get(preset_id)
    if not entry:
        raise HTTPException(status_code=404, detail="内置图库模板不存在")

    img_path = (GALLERY_ASSETS_DIR / entry["filename"]).resolve()
    if not str(img_path).startswith(str(GALLERY_ASSETS_DIR.resolve())) or not img_path.exists():
        raise HTTPException(status_code=404, detail="内置图库图像文件缺失")

    return Response(
        content=img_path.read_bytes(),
        media_type="image/jpeg",
        headers={"Cache-Control": "public, max-age=86400"},
    )


@router.post("/import-preset", response_model=MediaAssetRead)
async def import_gallery_preset(
    payload: GalleryPresetImportRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> MediaAssetRead:
    catalog = {item["id"]: item for item in _load_preset_catalog()}
    entry = catalog.get(payload.preset_id)
    if not entry:
        raise HTTPException(status_code=404, detail="内置图库模板不存在")

    img_path = (GALLERY_ASSETS_DIR / entry["filename"]).resolve()
    if not str(img_path).startswith(str(GALLERY_ASSETS_DIR.resolve())) or not img_path.exists():
        raise HTTPException(status_code=404, detail="内置图库图像文件缺失")

    rt = await get_runtime_settings(db)
    safe_filename = f"{entry['id']}.jpg"
    asset = await create_image_asset_from_bytes(
        db,
        owner_id=user.id,
        raw_bytes=img_path.read_bytes(),
        filename=safe_filename,
        mime_type="image/jpeg",
        detect_faces=True,
        network_mode=rt.network_mode,
    )
    await db.commit()
    await db.refresh(asset)
    return await serialize_media_asset(db, asset)


async def _search_pexels(
    client: httpx.AsyncClient, api_key: str, en_query: str, page: int
) -> tuple[int, list[OnlineGalleryItem]]:
    resp = await client.get(
        "https://api.pexels.com/v1/search",
        params={"query": en_query, "per_page": 18, "page": page},
        headers={"Authorization": api_key},
    )
    resp.raise_for_status()
    data = resp.json()
    items: list[OnlineGalleryItem] = []
    for p in data.get("photos") or []:
        src = p.get("src") or {}
        dl_url = src.get("large2x") or src.get("large") or src.get("original") or ""
        thumb_url = src.get("medium") or src.get("small") or dl_url
        if not dl_url:
            continue
        items.append(
            OnlineGalleryItem(
                id=f"pexels_{p.get('id')}",
                title=p.get("alt") or f"Pexels Portrait #{p.get('id')}",
                thumb_url=thumb_url,
                download_url=dl_url,
                fallback_url=thumb_url,
                width=int(p.get("width") or 0),
                height=int(p.get("height") or 0),
                creator=p.get("photographer") or "Pexels Creator",
                source="Pexels",
                license_label="Pexels 免版权许可",
            )
        )
    return int(data.get("total_results") or len(items)), items


async def _search_openverse_cc0(
    client: httpx.AsyncClient, en_query: str, page: int
) -> tuple[int, list[OnlineGalleryItem]]:
    async def _fetch(sources: str) -> dict[str, Any]:
        resp = await client.get(
            "https://api.openverse.org/v1/images/",
            params={
                "q": en_query,
                "license": "cc0,pdm",
                "category": "photograph",
                "source": sources,
                "page_size": 18,
                "page": page,
            },
        )
        resp.raise_for_status()
        return resp.json()

    data = await _fetch("stocksnap")
    results = list(data.get("results") or [])
    total = int(data.get("result_count") or 0)

    if len(results) < 6:
        extra = await _fetch("stocksnap,flickr")
        seen_ids = {r.get("id") for r in results}
        for r in extra.get("results") or []:
            if r.get("id") not in seen_ids:
                results.append(r)
                seen_ids.add(r.get("id"))
        total = max(total, int(extra.get("result_count") or len(results)))

    items: list[OnlineGalleryItem] = []
    for r in results[:18]:
        oid = str(r.get("id") or "")
        src_name = str(r.get("source") or "openverse").lower()
        thumb = str(r.get("thumbnail") or f"https://api.openverse.org/v1/images/{oid}/thumb/")
        orig_url = str(r.get("url") or thumb)
        # StockSnap CDN serves fast 960w JPEGs; Flickr uses Openverse Cloudflare proxy
        dl_url = orig_url if src_name == "stocksnap" else thumb
        raw_title = re.sub(r"<[^>]+>", "", str(r.get("title") or "CC0 Portrait")).strip()
        lic = str(r.get("license") or "cc0").upper()
        items.append(
            OnlineGalleryItem(
                id=f"ov_{oid}",
                title=raw_title[:80] or "CC0 Portrait",
                thumb_url=thumb,
                download_url=dl_url,
                fallback_url=thumb,
                width=int(r.get("width") or 0),
                height=int(r.get("height") or 0),
                creator=str(r.get("creator") or src_name.capitalize())[:60],
                source="StockSnap" if src_name == "stocksnap" else "Openverse CC0",
                license_label=f"{lic} 零版权公有领域",
            )
        )
    return total, items


@router.get("/online/search", response_model=OnlineGallerySearchResponse)
async def search_online_gallery(
    q: str = Query(default="亚洲女生", max_length=120),
    page: int = Query(default=1, ge=1, le=20),
    db: AsyncSession = Depends(get_db),
) -> OnlineGallerySearchResponse:
    rt = await get_runtime_settings(db)
    try:
        assert_url_allowed_for_mode("https://api.openverse.org/v1/images/", rt.network_mode)
    except EgressBlockedError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc

    en_query = translate_portrait_query(q)
    cfg = get_settings()
    headers = {"User-Agent": "ComfyStudioV3/3.0 (Royalty-Free Portrait Picker)"}

    try:
        async with httpx.AsyncClient(timeout=12.0, headers=headers, follow_redirects=True) as client:
            if cfg.pexels_api_key:
                total, items = await _search_pexels(client, cfg.pexels_api_key, en_query, page)
                provider = "pexels"
            else:
                total, items = await _search_openverse_cc0(client, en_query, page)
                provider = "openverse_cc0"
    except httpx.HTTPError as exc:
        raise HTTPException(
            status_code=502, detail=f"连接在线免版权图库超时或异常：{exc.__class__.__name__}"
        ) from exc

    return OnlineGallerySearchResponse(
        provider=provider,
        query=q,
        translated_query=en_query,
        page=page,
        total=total,
        items=items,
    )


@router.post("/online/import", response_model=MediaAssetRead)
async def import_online_gallery_image(
    payload: GalleryOnlineImportRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> MediaAssetRead:
    rt = await get_runtime_settings(db)
    try:
        validate_allowed_gallery_url(payload.image_url, rt.network_mode)
        if payload.fallback_url:
            validate_allowed_gallery_url(payload.fallback_url, rt.network_mode)
    except EgressBlockedError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc

    candidate_urls = [payload.image_url]
    if payload.fallback_url and payload.fallback_url != payload.image_url:
        candidate_urls.append(payload.fallback_url)

    raw_bytes: bytes | None = None
    last_err = ""
    headers = {"User-Agent": "Mozilla/5.0 (compatible; ComfyStudioV3/3.0)"}

    async with httpx.AsyncClient(timeout=20.0, headers=headers, follow_redirects=True) as client:
        for candidate in candidate_urls:
            try:
                resp = await client.get(candidate)
                resp.raise_for_status()
                if len(resp.content) > MAX_REMOTE_IMAGE_BYTES:
                    raise HTTPException(status_code=413, detail="远程图片超过 15MB 体积限制")
                raw_bytes = resp.content
                break
            except HTTPException:
                raise
            except Exception as exc:  # noqa: BLE001
                last_err = str(exc)

    if not raw_bytes:
        raise HTTPException(status_code=502, detail=f"拉取免版权原图失败：{last_err or '网络不可达'}")

    try:
        clean_jpg = _normalize_remote_stock_image(raw_bytes)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=400, detail=f"远程图片解码失败：{exc}") from exc

    slug = re.sub(r"[^a-zA-Z0-9_\u4e00-\u9fff-]+", "_", payload.title).strip("_")[:50] or "cc0_stock"
    asset = await create_image_asset_from_bytes(
        db,
        owner_id=user.id,
        raw_bytes=clean_jpg,
        filename=f"{slug}.jpg",
        mime_type="image/jpeg",
        detect_faces=True,
        network_mode=rt.network_mode,
    )
    await db.commit()
    await db.refresh(asset)
    return await serialize_media_asset(db, asset)
