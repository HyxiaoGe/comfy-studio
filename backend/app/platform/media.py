from __future__ import annotations

import hashlib
import io
import mimetypes
import uuid
from datetime import UTC, datetime
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, Response, UploadFile
from PIL import Image, ImageOps
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import get_current_user
from app.core.compliance import check_media_safety
from app.core.database import get_db
from app.core.models import DetectedFace, MediaAsset, User
from app.core.storage import get_storage
from app.platform.face_detector import detect_faces_in_bytes
from app.platform.schemas import BBoxNormalized, DetectedFaceRead, MediaAssetRead
from app.platform.settings import get_runtime_settings

router = APIRouter(prefix="/media", tags=["platform-media"])

MAX_UPLOAD_BYTES = 40 * 1024 * 1024


def build_media_url(asset_id: str) -> str:
    return f"/api/v1/platform/media/{asset_id}/raw"


def _normalize_image_bytes(raw_bytes: bytes, mime_type: str) -> tuple[bytes, int, int, str]:
    """Normalize EXIF orientation so browser display, CPU face boxes, and ComfyUI pixels align 1:1."""
    with Image.open(io.BytesIO(raw_bytes)) as img:
        orientation = img.getexif().get(0x0112, 1)
        transposed = ImageOps.exif_transpose(img)
        width, height = transposed.size
        if orientation != 1:
            buf = io.BytesIO()
            fmt = "PNG" if "png" in mime_type.lower() else "JPEG"
            out_mime = "image/png" if fmt == "PNG" else "image/jpeg"
            save_img = transposed if fmt == "PNG" else transposed.convert("RGB")
            save_img.save(buf, format=fmt, quality=95)
            return buf.getvalue(), width, height, out_mime
        return raw_bytes, width, height, mime_type


async def serialize_media_asset(db: AsyncSession, asset: MediaAsset) -> MediaAssetRead:
    faces_res = await db.execute(
        select(DetectedFace)
        .where(DetectedFace.media_asset_id == asset.id)
        .order_by(DetectedFace.face_index.asc())
    )
    face_rows = faces_res.scalars().all()
    faces_dto = [
        DetectedFaceRead(
            id=f.id,
            face_index=f.face_index,
            bbox=BBoxNormalized(**f.bbox_json),
            landmarks=f.landmarks_json or [],
            det_score=f.det_score,
        )
        for f in face_rows
    ]
    return MediaAssetRead(
        id=asset.id,
        filename=asset.filename,
        kind=asset.kind,
        mime_type=asset.mime_type,
        width=asset.width,
        height=asset.height,
        size_bytes=asset.size_bytes,
        sha256=asset.sha256,
        url=build_media_url(asset.id),
        detected_faces=faces_dto,
        created_at=asset.created_at,
    )


async def create_image_asset_from_bytes(
    db: AsyncSession,
    *,
    owner_id: str,
    raw_bytes: bytes,
    filename: str,
    mime_type: str = "image/png",
    detect_faces: bool = False,
    network_mode: str = "lan_only",
) -> MediaAsset:
    norm_bytes, width, height, final_mime = _normalize_image_bytes(raw_bytes, mime_type)
    mod_status = await check_media_safety(norm_bytes, network_mode=network_mode)
    sha256_hex = hashlib.sha256(norm_bytes).hexdigest()

    ext = mimetypes.guess_extension(final_mime) or Path(filename).suffix or ".png"
    month_prefix = datetime.now(UTC).strftime("%Y%m")
    asset_id = str(uuid.uuid4())
    object_key = f"images/{month_prefix}/{asset_id}{ext}"

    storage = get_storage()
    await storage.put_bytes(object_key, norm_bytes, final_mime)

    asset = MediaAsset(
        id=asset_id,
        owner_id=owner_id,
        bucket=storage.bucket_name,
        object_key=object_key,
        filename=filename or f"{asset_id}{ext}",
        kind="image",
        mime_type=final_mime,
        width=width,
        height=height,
        size_bytes=len(norm_bytes),
        sha256=sha256_hex,
        moderation_status=mod_status,
    )
    db.add(asset)
    await db.flush()

    if detect_faces:
        boxes = await detect_faces_in_bytes(norm_bytes)
        for box in boxes:
            db.add(
                DetectedFace(
                    media_asset_id=asset.id,
                    face_index=box.face_index,
                    bbox_json=box.bbox,
                    landmarks_json=box.landmarks,
                    det_score=box.det_score,
                )
            )
        await db.flush()

    return asset


@router.post("/upload", response_model=MediaAssetRead)
async def upload_media_endpoint(
    file: UploadFile = File(...),
    detect_faces: bool = Form(default=True),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> MediaAssetRead:
    raw = await file.read()
    if not raw:
        raise HTTPException(status_code=400, detail="上传文件内容为空")
    if len(raw) > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="文件体积超过 40MB 上限")

    mime = file.content_type or mimetypes.guess_type(file.filename or "")[0] or "image/png"
    if not mime.startswith("image/"):
        raise HTTPException(status_code=400, detail="当前接口仅支持图片格式上传")

    rt = await get_runtime_settings(db)
    try:
        asset = await create_image_asset_from_bytes(
            db,
            owner_id=user.id,
            raw_bytes=raw,
            filename=file.filename or "upload.png",
            mime_type=mime,
            detect_faces=detect_faces,
            network_mode=rt.network_mode,
        )
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=400, detail=f"解析图片失败：{exc}") from exc

    await db.commit()
    await db.refresh(asset)
    return await serialize_media_asset(db, asset)


@router.get("/{asset_id}", response_model=MediaAssetRead)
async def get_media_metadata(
    asset_id: str, db: AsyncSession = Depends(get_db)
) -> MediaAssetRead:
    asset = await db.get(MediaAsset, asset_id)
    if asset is None:
        raise HTTPException(status_code=404, detail="媒体资源不存在")
    return await serialize_media_asset(db, asset)


@router.post("/{asset_id}/detect-faces", response_model=MediaAssetRead)
async def redetect_media_faces(
    asset_id: str, db: AsyncSession = Depends(get_db)
) -> MediaAssetRead:
    asset = await db.get(MediaAsset, asset_id)
    if asset is None:
        raise HTTPException(status_code=404, detail="媒体资源不存在")

    storage = get_storage()
    raw = await storage.get_bytes(asset.object_key)
    boxes = await detect_faces_in_bytes(raw)

    await db.execute(delete(DetectedFace).where(DetectedFace.media_asset_id == asset.id))
    for box in boxes:
        db.add(
            DetectedFace(
                media_asset_id=asset.id,
                face_index=box.face_index,
                bbox_json=box.bbox,
                landmarks_json=box.landmarks,
                det_score=box.det_score,
            )
        )
    await db.commit()
    return await serialize_media_asset(db, asset)


@router.get("/{asset_id}/raw")
async def download_media_raw(
    asset_id: str, request: Request, db: AsyncSession = Depends(get_db)
) -> Response:
    asset = await db.get(MediaAsset, asset_id)
    if asset is None:
        raise HTTPException(status_code=404, detail="媒体资源不存在")

    etag = f'"{asset.sha256}"'
    if request.headers.get("if-none-match") == etag:
        return Response(status_code=304, headers={"ETag": etag})

    storage = get_storage()
    try:
        content = await storage.get_bytes(asset.object_key)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail="底层存储对象不存在") from exc

    return Response(
        content=content,
        media_type=asset.mime_type,
        headers={
            "ETag": etag,
            "Cache-Control": "private, max-age=86400",
            "Content-Disposition": f'inline; filename="{asset.filename}"',
        },
    )
