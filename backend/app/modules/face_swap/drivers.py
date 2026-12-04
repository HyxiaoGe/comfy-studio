from __future__ import annotations

import asyncio
import io
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFilter

from app.modules.face_swap.workflow_builder import (
    ComfyMappingInput,
    build_facefusion_v2_workflow,
    build_reactor_faceswap_workflow,
)
from app.platform.providers import ComfyUIClient

ProgressCb = Callable[[int, str], Awaitable[None]]

REF_FACE_RES = 640


@dataclass
class SourceImageItem:
    raw_bytes: bytes
    filename: str
    mime_type: str
    bbox: dict[str, float] | None = None


@dataclass
class SwapSourcePayload:
    target_face_index: int
    target_bbox: dict[str, float] | None
    source_items: list[SourceImageItem]
    source_face_index: int = 0


def _extract_padded_square(
    rgb_arr: np.ndarray, cx: float, cy: float, side: int
) -> tuple[np.ndarray, int, int, tuple[int, int, int, int]]:
    h, w = rgb_arr.shape[:2]
    half = side // 2
    x1 = int(round(cx)) - half
    y1 = int(round(cy)) - half
    x2 = x1 + side
    y2 = y1 + side

    pad_left = max(0, -x1)
    pad_top = max(0, -y1)
    pad_right = max(0, x2 - w)
    pad_bot = max(0, y2 - h)

    vx1 = max(0, x1)
    vy1 = max(0, y1)
    vx2 = min(w, x2)
    vy2 = min(h, y2)

    sub = rgb_arr[vy1:vy2, vx1:vx2]
    if pad_left or pad_top or pad_right or pad_bot:
        sub = cv2.copyMakeBorder(
            sub,
            pad_top,
            pad_bot,
            pad_left,
            pad_right,
            borderType=cv2.BORDER_REPLICATE,
        )
    return sub, x1, y1, (vx1, vy1, vx2, vy2)


def _prepare_uniform_ref_png_sync(item: SourceImageItem) -> bytes:
    """Crop a 2.4x portrait square around the detected source face and resize to 640x640."""
    with Image.open(io.BytesIO(item.raw_bytes)) as im:
        rgb = np.array(im.convert("RGB"))
    h, w = rgb.shape[:2]
    if item.bbox:
        fx = item.bbox["x"] * w
        fy = item.bbox["y"] * h
        fw = item.bbox["w"] * w
        fh = item.bbox["h"] * h
        cx = fx + fw * 0.5
        cy = fy + fh * 0.5
        side = max(256, int(max(fw, fh) * 2.4))
    else:
        cx, cy = w * 0.5, h * 0.45
        side = min(w, h)

    patch, _, _, _ = _extract_padded_square(rgb, cx, cy, side)
    pil_patch = Image.fromarray(patch).resize(
        (REF_FACE_RES, REF_FACE_RES), Image.Resampling.LANCZOS
    )
    buf = io.BytesIO()
    pil_patch.save(buf, format="PNG")
    return buf.getvalue()


def _pick_model(avail: list[str], preferred_substrings: list[str], fallback: str) -> str:
    for sub in preferred_substrings:
        for item in avail:
            if sub.lower() in item.lower():
                return item
    return avail[0] if avail else fallback


async def execute_comfyui_faceswap(
    *,
    comfy_url: str,
    network_mode: str,
    target_bytes: bytes,
    target_filename: str,
    target_mime: str,
    sources: list[SwapSourcePayload],
    face_restore_model: str,
    face_restore_visibility: float,
    codeformer_weight: float,
    progress_cb: ProgressCb,
    swapper_model: str = "auto",
    likeness_boost: float = 0.52,
    color_match_strength: float = 0.85,
    occlusion_protect: bool = True,
) -> tuple[bytes, str]:
    client = ComfyUIClient(comfy_url, network_mode)
    await progress_cb(12, "正在校验 3060 ComfyUI 引擎与模型状态")
    caps = await client.probe_capabilities(timeout=5.0)
    if not caps.get("v2_pro_ready") and not caps.get("reactor_ready"):
        raise RuntimeError("局域网 3060 ComfyUI 未就绪换脸节点，请参考 docs/COMFYUI_3060_FACESWAP_SETUP.md")

    avail_restore = caps.get("face_restore_models") or []
    effective_restore = face_restore_model
    if effective_restore != "none" and avail_restore and effective_restore not in avail_restore:
        effective_restore = _pick_model(
            avail_restore, ["gpen", "codeformer", "gfpgan"], "codeformer-v0.1.0.pth"
        )

    uploaded_temp_files: list[str] = []
    ref_upload_cache: dict[int, str] = {}

    try:
        await progress_cb(20, "正在对齐多角度源脸特征并传输至内网 3060")
        mapping_ref_names: list[list[str]] = []
        for s_idx, src_payload in enumerate(sources):
            names_for_mapping: list[str] = []
            for r_idx, item in enumerate(src_payload.source_items[:5]):
                cache_key = hash((item.raw_bytes, str(item.bbox)))
                if cache_key not in ref_upload_cache:
                    norm_ref_png = await asyncio.to_thread(_prepare_uniform_ref_png_sync, item)
                    up_name = await client.upload_image(
                        f"ref_{s_idx}_{r_idx}.png", norm_ref_png, "image/png"
                    )
                    ref_upload_cache[cache_key] = up_name
                    uploaded_temp_files.append(up_name)
                names_for_mapping.append(ref_upload_cache[cache_key])
            mapping_ref_names.append(names_for_mapping)

        target_comfy_name = await client.upload_image(
            f"target_{target_filename}", target_bytes, target_mime
        )
        uploaded_temp_files.append(target_comfy_name)

        comfy_mappings = [
            ComfyMappingInput(
                target_face_index=src.target_face_index,
                source_comfy_images=ref_names,
                source_face_index=0,
                target_bbox=src.target_bbox,
            )
            for src, ref_names in zip(sources, mapping_ref_names, strict=True)
        ]

        if caps.get("v2_pro_ready"):
            workflow = build_facefusion_v2_workflow(
                target_comfy_image=target_comfy_name,
                mappings=comfy_mappings,
                swapper_model=swapper_model,
                pixel_boost="256x256",
                likeness_boost=likeness_boost,
                face_restore_model=effective_restore,
                face_restore_visibility=face_restore_visibility,
                codeformer_weight=codeformer_weight,
                color_match_strength=color_match_strength,
                occlusion_protect=occlusion_protect,
            )
        else:
            workflow = build_reactor_faceswap_workflow(
                target_comfy_image=target_comfy_name,
                mappings=comfy_mappings,
                face_restore_model=effective_restore,
                face_restore_visibility=face_restore_visibility,
                codeformer_weight=codeformer_weight,
            )

        out_bytes, out_mime = await client.execute_workflow_for_image(
            workflow, progress_cb=progress_cb, timeout_sec=180.0
        )
        return out_bytes, out_mime
    finally:
        await client.cleanup_remote_files(uploaded_temp_files)


def _mock_faceswap_sync(target_bytes: bytes, sources: list[SwapSourcePayload]) -> bytes:
    """Deterministic offline visual blend used for zero-GPU dev and CI tests."""
    with Image.open(io.BytesIO(target_bytes)) as base_im:
        canvas = base_im.convert("RGBA")
        tw, th = canvas.size

        for src in sources:
            first_src = src.source_items[0]
            with Image.open(io.BytesIO(first_src.raw_bytes)) as src_im:
                src_rgba = src_im.convert("RGBA")
                sw, sh = src_rgba.size
                sb = first_src.bbox or {"x": 0.2, "y": 0.15, "w": 0.6, "h": 0.6}
                crop_box = (
                    int(sb["x"] * sw),
                    int(sb["y"] * sh),
                    max(int(sb["x"] * sw) + 8, int((sb["x"] + sb["w"]) * sw)),
                    max(int(sb["y"] * sh) + 8, int((sb["y"] + sb["h"]) * sh)),
                )
                face_patch = src_rgba.crop(crop_box)

                tb = src.target_bbox or {"x": 0.25, "y": 0.15, "w": 0.5, "h": 0.5}
                dst_w = max(16, int(tb["w"] * tw))
                dst_h = max(16, int(tb["h"] * th))
                dst_x = int(tb["x"] * tw)
                dst_y = int(tb["y"] * th)

                resized_patch = face_patch.resize((dst_w, dst_h), Image.Resampling.LANCZOS)
                mask = Image.new("L", (dst_w, dst_h), 0)
                draw = ImageDraw.Draw(mask)
                pad_x = max(2, dst_w // 12)
                pad_y = max(2, dst_h // 12)
                draw.ellipse((pad_x, pad_y, dst_w - pad_x, dst_h - pad_y), fill=235)
                blur_r = max(2, min(dst_w, dst_h) // 10)
                mask = mask.filter(ImageFilter.GaussianBlur(blur_r))
                canvas.paste(resized_patch, (dst_x, dst_y), mask)

        badge = ImageDraw.Draw(canvas)
        badge.rectangle((12, 12, 178, 40), fill=(15, 23, 42, 200))
        badge.text((22, 20), "MOCK ENGINE PREVIEW", fill=(248, 250, 252, 255))

        out = io.BytesIO()
        canvas.convert("RGB").save(out, format="PNG")
        return out.getvalue()


async def execute_mock_faceswap(
    *,
    target_bytes: bytes,
    sources: list[SwapSourcePayload],
    progress_cb: ProgressCb,
) -> tuple[bytes, str]:
    await progress_cb(35, "Mock 演示引擎：正在对齐人脸框")
    await asyncio.sleep(0.1)
    out_bytes = await asyncio.to_thread(_mock_faceswap_sync, target_bytes, sources)
    await progress_cb(85, "Mock 演示引擎：正在生成预览融合图")
    return out_bytes, "image/png"
