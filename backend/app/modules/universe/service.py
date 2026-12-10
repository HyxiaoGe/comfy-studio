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
from app.modules.universe.workflow_builder import build_universe_comfy_workflow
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
    """Probe SDXL checkpoint + optional InstantID bone-structure models on ComfyUI."""
    info: dict[str, Any] = {
        "ckpt_name": "Juggernaut-XL_v9_RunDiffusionPhoto_v2.safetensors",
        "use_instantid": False,
        "instantid_file": "ip-adapter.bin",
        "instantid_controlnet": "instantid-controlnet-sdxl.safetensors",
    }
    try:
        ComfyUIClient(comfy_url, network_mode)
        base = comfy_url.rstrip("/")
        async with httpx.AsyncClient(timeout=4.0) as http:
            ckpt_r, iid_r, cn_r, adv_r = await asyncio.gather(
                http.get(f"{base}/object_info/CheckpointLoaderSimple"),
                http.get(f"{base}/object_info/InstantIDModelLoader"),
                http.get(f"{base}/object_info/ControlNetLoader"),
                http.get(f"{base}/object_info/ApplyInstantIDAdvanced"),
                return_exceptions=True,
            )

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

            if (
                isinstance(iid_r, httpx.Response)
                and iid_r.status_code == 200
                and isinstance(cn_r, httpx.Response)
                and cn_r.status_code == 200
                and isinstance(adv_r, httpx.Response)
                and adv_r.status_code == 200
                and "ApplyInstantIDAdvanced" in adv_r.json()
            ):
                iid_files = (
                    iid_r.json()
                    .get("InstantIDModelLoader", {})
                    .get("input", {})
                    .get("required", {})
                    .get("instantid_file", [[]])[0]
                )
                cn_files = (
                    cn_r.json()
                    .get("ControlNetLoader", {})
                    .get("input", {})
                    .get("required", {})
                    .get("control_net_name", [[]])[0]
                )
                iid_cn = next(
                    (str(c) for c in (cn_files or []) if "instantid" in str(c).lower()),
                    None,
                )
                if isinstance(iid_files, list) and iid_files and iid_cn:
                    info["use_instantid"] = True
                    info["instantid_file"] = str(iid_files[0])
                    info["instantid_controlnet"] = iid_cn
    except Exception:  # noqa: BLE001
        pass
    return info


def _build_medium_shot_kps_canvas_sync(
    ref_face_640_png: bytes, width: int, height: int, seed: int
) -> bytes:
    """
    Place the 640x640 uniform portrait crop onto a (width x height) composition canvas at
    golden-ratio medium-shot head scale (~46% of min-side) with subtle rule-of-thirds & tilt
    variation per seed so InstantID generates the true skull/hairline while varying poses!
    """
    rng = random.Random(seed)
    canvas = Image.new("RGB", (width, height), color=(38, 38, 42))
    with Image.open(io.BytesIO(ref_face_640_png)) as im:
        rgb = im.convert("RGB")

    tilt_deg = rng.uniform(-4.5, 4.5)
    if abs(tilt_deg) > 0.4:
        rgb = rgb.rotate(tilt_deg, resample=Image.Resampling.BICUBIC, expand=False)

    scale_factor = rng.uniform(0.45, 0.50) if width >= height else rng.uniform(0.47, 0.52)
    head_side = int(round(min(width, height) * scale_factor))
    resized = rgb.resize((head_side, head_side), Image.Resampling.LANCZOS)

    x_jitter = int(round(width * rng.uniform(-0.045, 0.045)))
    y_ratio = rng.uniform(0.075, 0.115) if width >= height else rng.uniform(0.085, 0.125)
    px = max(0, min(width - head_side, (width - head_side) // 2 + x_jitter))
    py = max(0, min(height - head_side, int(round(height * y_ratio))))

    canvas.paste(resized, (px, py))
    buf = io.BytesIO()
    canvas.save(buf, format="PNG")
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
    face_idx = 0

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
            if i == 0 and 0 <= face_idx < len(f_rows):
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
    width, height = (1152, 896) if req.aspect_ratio == "cinema" else (896, 1152)

    await ctx.update_progress(8, "正在提取主角骨相特征与构思平行宇宙镜头")
    asset_ids, source_items = await _load_source_items(ctx.db, req)

    sdxl_prompt, theme_title, sub_zh, sub_en = await resolve_universe_prompt_and_subtitle(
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
        await ctx.update_progress(45, "本地 Mock 引擎正在渲染平行宇宙预览")
        raw_scene_bytes = await asyncio.to_thread(
            _render_mock_universe_scene, source_items[0].raw_bytes, width, height, seed
        )
        used_provider = "local_mock"
    else:
        client = ComfyUIClient(rt.lan_comfyui_url, rt.network_mode)
        probe = await client.probe_capabilities(timeout=4.0)
        if not (probe.get("v2_pro_ready") or probe.get("reactor_ready")):
            raise RuntimeError("3060 ComfyUI 未检测到 V2.3 锁脸节点")

        uni_models = await _probe_universe_models(rt.lan_comfyui_url, rt.network_mode)
        await ctx.update_progress(18, "正在同步主角骨相与发型特征至 3060")

        uploaded_names: list[str] = []
        kps_up_name: str | None = None
        try:
            first_ref_png = b""
            for idx, item in enumerate(source_items):
                ref_png = await asyncio.to_thread(_prepare_uniform_ref_png_sync, item)
                if idx == 0:
                    first_ref_png = ref_png
                up_name = await client.upload_image(
                    f"uni_ref_{idx}.png", ref_png, "image/png"
                )
                uploaded_names.append(up_name)

            if uni_models["use_instantid"] and first_ref_png:
                kps_png = await asyncio.to_thread(
                    _build_medium_shot_kps_canvas_sync, first_ref_png, width, height, seed
                )
                kps_up_name = await client.upload_image(
                    "uni_kps_guide.png", kps_png, "image/png"
                )
                uploaded_names.append(kps_up_name)

            workflow = build_universe_comfy_workflow(
                checkpoint_name=uni_models["ckpt_name"],
                positive_prompt=sdxl_prompt,
                width=width,
                height=height,
                seed=seed,
                steps=22,
                cfg=3.7 if uni_models["use_instantid"] else 5.2,
                source_comfy_images=uploaded_names[: len(source_items)],
                kps_guide_comfy_image=kps_up_name,
                use_instantid=bool(uni_models["use_instantid"]),
                instantid_file=uni_models["instantid_file"],
                instantid_controlnet=uni_models["instantid_controlnet"],
                use_v2_pro=bool(probe.get("v2_pro_ready")),
                likeness_boost=req.likeness_boost,
            )
            await ctx.update_progress(28, f"正在穿越「{theme_title}」平行宇宙（骨相+五官双锁）...")
            raw_scene_bytes, _ = await client.execute_workflow_for_image(
                workflow, progress_cb=ctx.update_progress, timeout_sec=180.0
            )
            used_provider = "lan_comfyui"
        finally:
            if uploaded_names:
                await client.cleanup_remote_files(uploaded_names)

    await ctx.update_progress(92, "正在压制 35mm 电影画幅与双语台词")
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
