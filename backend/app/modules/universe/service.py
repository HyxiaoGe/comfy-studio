from __future__ import annotations

import asyncio
import io
import random
from typing import Any

import httpx
from PIL import Image, ImageDraw
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.models import DetectedFace, Identity, MediaAsset, User
from app.core.storage import get_storage
from app.modules.face_swap.drivers import SourceImageItem, _prepare_uniform_ref_png_sync
from app.modules.universe.cinema_fx import apply_cinema_finishing
from app.modules.universe.schemas import UniverseJobCreate
from app.modules.universe.themes import resolve_universe_prompt_and_subtitle
from app.modules.universe.workflow_builder import (
    build_flux_kontext_universe_workflow,
    build_universe_comfy_workflow,
)
from app.platform.identities import get_identity_reference_ids
from app.platform.media import build_media_url, create_image_asset_from_bytes
from app.platform.providers import ComfyUIClient
from app.platform.schemas import TaskRead
from app.platform.settings import get_runtime_settings
from app.platform.tasks import (
    TaskExecutionContext,
    TaskExecutionResult,
    create_and_dispatch_task,
    register_task_handler,
)

MODULE_NAME = "universe"
TASK_TYPE_PORTRAIT = "portrait_generate"


async def _probe_universe_models(comfy_url: str, network_mode: str) -> dict[str, Any]:
    """Probe FLUX.1 Kontext Dev (preferred) or SDXL + InstantID fallback on ComfyUI."""
    info: dict[str, Any] = {
        "use_flux_kontext": False,
        "kontext_unet": "flux1-dev-kontext_fp8_scaled.safetensors",
        "clip_l": "clip_l.safetensors",
        "t5_xxl": "t5xxl_fp8_e4m3fn_scaled.safetensors",
        "flux_vae": "ae.safetensors",
        "ckpt_name": "Juggernaut-XL_v9_RunDiffusionPhoto_v2.safetensors",
        "use_instantid": False,
        "instantid_file": "ip-adapter.bin",
        "instantid_controlnet": "instantid-controlnet-sdxl.safetensors",
    }
    try:
        ComfyUIClient(comfy_url, network_mode)
        base = comfy_url.rstrip("/")
        async with httpx.AsyncClient(timeout=4.5) as http:
            unet_r, dclip_r, vae_r, ref_r, ckpt_r = await asyncio.gather(
                http.get(f"{base}/object_info/UNETLoader"),
                http.get(f"{base}/object_info/DualCLIPLoader"),
                http.get(f"{base}/object_info/VAELoader"),
                http.get(f"{base}/object_info/ReferenceLatent"),
                http.get(f"{base}/object_info/CheckpointLoaderSimple"),
                return_exceptions=True,
            )

            # 1. Check for FLUX.1 Kontext Dev native full-identity engine
            if (
                isinstance(unet_r, httpx.Response)
                and unet_r.status_code == 200
                and isinstance(dclip_r, httpx.Response)
                and dclip_r.status_code == 200
                and isinstance(vae_r, httpx.Response)
                and vae_r.status_code == 200
                and isinstance(ref_r, httpx.Response)
                and ref_r.status_code == 200
                and "ReferenceLatent" in ref_r.json()
            ):
                unets = (
                    unet_r.json()
                    .get("UNETLoader", {})
                    .get("input", {})
                    .get("required", {})
                    .get("unet_name", [[]])[0]
                )
                clips = (
                    dclip_r.json()
                    .get("DualCLIPLoader", {})
                    .get("input", {})
                    .get("required", {})
                    .get("clip_name1", [[]])[0]
                )
                vaes = (
                    vae_r.json()
                    .get("VAELoader", {})
                    .get("input", {})
                    .get("required", {})
                    .get("vae_name", [[]])[0]
                )
                kx_unet = next(
                    (str(u) for u in (unets or []) if "kontext" in str(u).lower()),
                    None,
                )
                clip_l = next(
                    (str(c) for c in (clips or []) if "clip_l" in str(c).lower()),
                    None,
                )
                t5 = next(
                    (str(c) for c in (clips or []) if "t5" in str(c).lower()),
                    None,
                )
                ae = next(
                    (str(v) for v in (vaes or []) if "ae" in str(v).lower()),
                    None,
                )
                if kx_unet and clip_l and t5 and ae:
                    info["use_flux_kontext"] = True
                    info["kontext_unet"] = kx_unet
                    info["clip_l"] = clip_l
                    info["t5_xxl"] = t5
                    info["flux_vae"] = ae

            if isinstance(ckpt_r, httpx.Response) and ckpt_r.status_code == 200:
                ckpts = (
                    ckpt_r.json()
                    .get("CheckpointLoaderSimple", {})
                    .get("input", {})
                    .get("required", {})
                    .get("ckpt_name", [[]])[0]
                )
                if isinstance(ckpts, list) and ckpts:
                    picked_ckpt = str(ckpts[0])
                    for pref in ("juggernaut", "realvis", "xl"):
                        match = next((str(c) for c in ckpts if pref in str(c).lower()), None)
                        if match:
                            picked_ckpt = match
                            break
                    info["ckpt_name"] = picked_ckpt
    except Exception:  # noqa: BLE001
        pass
    return info


def _prepare_kontext_portrait_png_sync(item: SourceImageItem) -> bytes:
    """
    Prepare a crisp 4:5 head-and-shoulders reference portrait (768x960) so FLUX.1 Kontext
    captures 100% of the protagonist's hairstyle (dreadlocks, blonde sweep, bangs), glasses,
    jawline, age, and facial structure without background clutter.
    """
    with Image.open(io.BytesIO(item.raw_bytes)) as im:
        rgb = im.convert("RGB")

    w, h = rgb.size
    if item.bbox:
        fx = item.bbox["x"] * w
        fy = item.bbox["y"] * h
        fw = item.bbox["w"] * w
        fh = item.bbox["h"] * h
        cx = fx + fw * 0.5
        cy = fy + fh * 0.52

        crop_w = min(float(w), max(fw * 2.8, 320.0))
        crop_h = min(float(h), crop_w * 1.25)
        crop_w = min(float(w), crop_h * 0.85) if crop_h == float(h) else crop_w

        x1 = max(0, min(w - int(crop_w), int(round(cx - crop_w * 0.5))))
        y1 = max(0, min(h - int(crop_h), int(round(cy - crop_h * 0.46))))
        rgb = rgb.crop((x1, y1, x1 + int(crop_w), y1 + int(crop_h)))

    long_edge = max(rgb.width, rgb.height)
    if long_edge > 960:
        sc = 960.0 / float(long_edge)
        rgb = rgb.resize(
            (max(1, int(rgb.width * sc)), max(1, int(rgb.height * sc))),
            Image.Resampling.LANCZOS,
        )

    buf = io.BytesIO()
    rgb.save(buf, format="PNG")
    return buf.getvalue()


def _render_mock_universe_scene(
    source_bytes: bytes, width: int, height: int, seed: int
) -> bytes:
    """Offline mock renderer for unit tests & no-GPU dev previews."""
    rng = random.Random(seed)
    base = Image.new(
        "RGB",
        (width, height),
        color=(rng.randint(14, 38), rng.randint(24, 56), rng.randint(36, 78)),
    )
    draw = ImageDraw.Draw(base)
    draw.ellipse(
        (width * 0.15, height * 0.08, width * 0.85, height * 0.82),
        outline=(90, 180, 160),
        width=3,
    )
    with Image.open(io.BytesIO(source_bytes)) as src_im:
        thumb = src_im.convert("RGB").resize((240, 240), Image.Resampling.LANCZOS)
        base.paste(thumb, ((width - 240) // 2, max(24, (height - 280) // 2)))
    buf = io.BytesIO()
    base.save(buf, format="PNG")
    return buf.getvalue()


async def _load_source_items(
    db: AsyncSession, req: UniverseJobCreate
) -> tuple[list[str], list[SourceImageItem]]:
    asset_ids: list[str] = []
    face_idx: int | None = None

    if req.identity_id:
        ident = await db.get(Identity, req.identity_id)
        if ident is None:
            raise ValueError("所选人物库角色不存在")
        asset_ids = get_identity_reference_ids(ident)
        face_idx = ident.face_index
    elif req.source_asset_ids:
        asset_ids = list(dict.fromkeys(req.source_asset_ids))[:5]
    elif req.source_asset_id:
        asset_ids = [req.source_asset_id]
    else:
        raise ValueError("请先选择或上传源人脸 A")

    storage = get_storage()
    items: list[SourceImageItem] = []
    for i, aid in enumerate(asset_ids):
        asset = await db.get(MediaAsset, aid)
        if asset is None:
            continue
        raw = await storage.get_bytes(asset.object_key)
        f_res = await db.execute(
            select(DetectedFace)
            .where(DetectedFace.media_asset_id == asset.id)
            .order_by(DetectedFace.face_index.asc())
        )
        f_rows = f_res.scalars().all()
        picked_bbox: dict[str, float] | None = None
        if f_rows:
            if i == 0 and face_idx is not None and 0 <= face_idx < len(f_rows):
                picked_bbox = f_rows[face_idx].bbox_json
            else:
                best = max(f_rows, key=lambda r: r.bbox_json["w"] * r.bbox_json["h"])
                picked_bbox = best.bbox_json
        items.append(
            SourceImageItem(
                raw_bytes=raw,
                filename=asset.filename,
                mime_type=asset.mime_type,
                bbox=picked_bbox,
            )
        )

    if not items:
        raise ValueError("未找到可用的源人脸图片资源")
    return asset_ids, items


async def submit_universe_job(
    db: AsyncSession, user: User, body: UniverseJobCreate
) -> TaskRead:
    if not (body.identity_id or body.source_asset_id or body.source_asset_ids):
        raise ValueError("请先选择或上传源人脸 A")

    rt = await get_runtime_settings(db)
    chosen_provider = "local_mock" if body.provider == "local_mock" else "lan_comfyui"

    payload = body.model_dump(mode="json")
    if not payload.get("seed"):
        payload["seed"] = random.randint(10_000_000, 999_999_999)

    return await create_and_dispatch_task(
        db,
        user=user,
        module=MODULE_NAME,
        task_type=TASK_TYPE_PORTRAIT,
        network_mode=rt.network_mode,
        provider_name=chosen_provider,
        input_json=payload,
        credit_cost=0,
    )


async def _handle_universe_task(ctx: TaskExecutionContext) -> TaskExecutionResult:
    req = UniverseJobCreate.model_validate(ctx.task.input_json)
    rt = await get_runtime_settings(ctx.db)
    seed = int(req.seed or random.randint(10_000_000, 999_999_999))

    await ctx.update_progress(8, "正在读取主角全貌、发型与骨相特征")
    asset_ids, source_items = await _load_source_items(ctx.db, req)

    gen_prompt, theme_title, sub_zh, sub_en = await resolve_universe_prompt_and_subtitle(
        theme_id=req.theme_id,
        custom_prompt=req.custom_prompt,
        gender_style=req.gender_style,
        enable_subtitle=req.enable_subtitle,
        custom_subtitle_zh=req.custom_subtitle_zh,
        custom_subtitle_en=req.custom_subtitle_en,
        network_mode=rt.network_mode,
    )

    used_provider = ctx.task.provider_name
    raw_scene_bytes: bytes

    if req.provider == "local_mock":
        width, height = (960, 720) if req.aspect_ratio == "cinema" else (720, 960)
        await ctx.update_progress(45, "本地 Mock 引擎正在渲染平行宇宙预览")
        raw_scene_bytes = await asyncio.to_thread(
            _render_mock_universe_scene, source_items[0].raw_bytes, width, height, seed
        )
        used_provider = "local_mock"
    else:
        client = ComfyUIClient(rt.lan_comfyui_url, rt.network_mode)
        probe = await client.probe_capabilities(timeout=4.0)
        uni_models = await _probe_universe_models(rt.lan_comfyui_url, rt.network_mode)

        uploaded_names: list[str] = []
        try:
            if uni_models["use_flux_kontext"]:
                width, height = (960, 720) if req.aspect_ratio == "cinema" else (720, 960)
                await ctx.update_progress(16, "正在同步主角高清肖像潜空间至 FLUX.1 Kontext")
                kx_ref_png = await asyncio.to_thread(
                    _prepare_kontext_portrait_png_sync, source_items[0]
                )
                up_name = await client.upload_image(
                    "uni_kontext_ref.png", kx_ref_png, "image/png"
                )
                uploaded_names.append(up_name)

                workflow = build_flux_kontext_universe_workflow(
                    unet_name=uni_models["kontext_unet"],
                    clip_l_name=uni_models["clip_l"],
                    t5_name=uni_models["t5_xxl"],
                    vae_name=uni_models["flux_vae"],
                    positive_prompt=gen_prompt,
                    source_comfy_image=up_name,
                    width=width,
                    height=height,
                    seed=seed,
                    steps=13,
                    guidance=2.6,
                )
                await ctx.update_progress(
                    25, f"FLUX.1 Kontext 正在实拍「{theme_title}」（全发型与骨相锁定）..."
                )
                raw_scene_bytes, _ = await client.execute_workflow_for_image(
                    workflow, progress_cb=ctx.update_progress, timeout_sec=240.0
                )
            else:
                width, height = (1152, 896) if req.aspect_ratio == "cinema" else (896, 1152)
                for idx, item in enumerate(source_items):
                    ref_png = await asyncio.to_thread(_prepare_uniform_ref_png_sync, item)
                    up_name = await client.upload_image(
                        f"uni_ref_{idx}.png", ref_png, "image/png"
                    )
                    uploaded_names.append(up_name)
                workflow = build_universe_comfy_workflow(
                    checkpoint_name=uni_models["ckpt_name"],
                    positive_prompt=gen_prompt,
                    width=width,
                    height=height,
                    seed=seed,
                    source_comfy_images=uploaded_names,
                    use_v2_pro=bool(probe.get("v2_pro_ready")),
                    likeness_boost=req.likeness_boost,
                )
                await ctx.update_progress(25, f"正在穿越「{theme_title}」平行宇宙...")
                raw_scene_bytes, _ = await client.execute_workflow_for_image(
                    workflow, progress_cb=ctx.update_progress, timeout_sec=210.0
                )
            used_provider = "lan_comfyui"
        finally:
            if uploaded_names:
                await client.cleanup_remote_files(uploaded_names)

    await ctx.update_progress(94, "正在压制 35mm 电影画幅与双语台词")
    final_png = await asyncio.to_thread(
        apply_cinema_finishing,
        raw_scene_bytes,
        cinema_letterbox=req.cinema_letterbox,
        subtitle_zh=sub_zh if req.enable_subtitle else "",
        subtitle_en=sub_en if req.enable_subtitle else "",
    )

    out_asset = await create_image_asset_from_bytes(
        ctx.db,
        owner_id=ctx.task.owner_id,
        raw_bytes=final_png,
        filename=f"universe_{req.theme_id}_{seed}.png",
        mime_type="image/png",
        detect_faces=False,
        network_mode=rt.network_mode,
    )

    return TaskExecutionResult(
        result_asset_id=out_asset.id,
        provider_name=used_provider,
        output_json={
            "theme_id": req.theme_id,
            "theme_title": theme_title,
            "seed": seed,
            "aspect_ratio": req.aspect_ratio,
            "gender_style": req.gender_style,
            "subtitle_zh": sub_zh if req.enable_subtitle else "",
            "subtitle_en": sub_en if req.enable_subtitle else "",
            "source_asset_ids": asset_ids,
            "result_asset_id": out_asset.id,
            "result_url": build_media_url(out_asset.id),
            "width": out_asset.width,
            "height": out_asset.height,
        },
    )


def register_universe_handlers() -> None:
    register_task_handler(MODULE_NAME, TASK_TYPE_PORTRAIT, _handle_universe_task)
