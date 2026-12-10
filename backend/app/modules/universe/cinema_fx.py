from __future__ import annotations

import io
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

_CANDIDATE_CJK_FONTS = (
    "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/System/Library/Fonts/PingFang.ttc",
    "/System/Library/Fonts/STHeiti Medium.ttc",
    "/System/Library/Fonts/Hiragino Sans GB.ttc",
)


def _load_font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    for fp in _CANDIDATE_CJK_FONTS:
        if Path(fp).exists():
            try:
                return ImageFont.truetype(fp, size=size)
            except OSError:
                continue
    return ImageFont.load_default()


def apply_cinema_finishing(
    image_bytes: bytes,
    *,
    cinema_letterbox: bool = True,
    subtitle_zh: str = "",
    subtitle_en: str = "",
) -> bytes:
    """Apply Criterion/35mm cinema letterbox framing and crisp bilingual movie subtitles."""
    clean_zh = subtitle_zh.strip()
    clean_en = subtitle_en.strip()
    if not cinema_letterbox and not clean_zh and not clean_en:
        return image_bytes

    with Image.open(io.BytesIO(image_bytes)) as raw:
        img = raw.convert("RGB")

    w, h = img.size
    arr = np.array(img, dtype=np.float32)

    # Subtle bottom shadow vignette so cinema subtitles stay 100% legible over bright scenes
    if clean_zh or clean_en:
        grad_h = int(h * 0.24)
        if grad_h > 8:
            y_ramp = np.linspace(0.0, 0.48, grad_h, dtype=np.float32)[:, None, None]
            arr[h - grad_h :, :, :] *= 1.0 - y_ramp

    bar_h = 0
    if cinema_letterbox:
        # Classic 2.39:1 matte bar thickness on landscape, thinner subtle cinema matte on vertical
        bar_ratio = 0.082 if w >= h else 0.048
        bar_h = max(18, int(round(h * bar_ratio)))
        arr[:bar_h, :, :] = 6.0
        arr[h - bar_h :, :, :] = 6.0

    canvas = Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8))
    draw = ImageDraw.Draw(canvas)

    if clean_zh or clean_en:
        zh_size = max(18, int(round(min(w, h) * 0.034)))
        en_size = max(13, int(round(zh_size * 0.64)))
        font_zh = _load_font(zh_size)
        font_en = _load_font(en_size)

        bottom_cursor = h - bar_h - max(16, int(h * 0.028))

        if clean_en:
            en_bbox = draw.textbbox((0, 0), clean_en, font=font_en)
            en_w = en_bbox[2] - en_bbox[0]
            en_h = en_bbox[3] - en_bbox[1]
            en_x = max(16, (w - en_w) // 2)
            en_y = bottom_cursor - en_h
            draw.text(
                (en_x, en_y),
                clean_en,
                font=font_en,
                fill=(236, 240, 245),
                stroke_width=2,
                stroke_fill=(8, 10, 14),
            )
            bottom_cursor = en_y - max(6, int(zh_size * 0.22))

        if clean_zh:
            zh_bbox = draw.textbbox((0, 0), clean_zh, font=font_zh)
            zh_w = zh_bbox[2] - zh_bbox[0]
            zh_h = zh_bbox[3] - zh_bbox[1]
            zh_x = max(16, (w - zh_w) // 2)
            zh_y = bottom_cursor - zh_h
            draw.text(
                (zh_x, zh_y),
                clean_zh,
                font=font_zh,
                fill=(248, 218, 104),
                stroke_width=max(2, zh_size // 11),
                stroke_fill=(8, 10, 14),
            )

    out = io.BytesIO()
    canvas.save(out, format="PNG")
    return out.getvalue()
