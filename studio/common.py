#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""通用小工具：文件名校验、参考素材路径解析、字幕 VTT、请求体解码。"""
import base64
import os
import re
import urllib.parse

from studio import config
from studio.config import DEFAULT_HEIGHT, DEFAULT_WIDTH


def _format_vtt_ts(sec):
    ms_total = max(0, int(round(float(sec or 0) * 1000)))
    hh = ms_total // 3600000
    mm = (ms_total % 3600000) // 60000
    ss = (ms_total % 60000) // 1000
    ms = ms_total % 1000
    return f"{hh:02d}:{mm:02d}:{ss:02d}.{ms:03d}"


def build_webvtt(raw_text, total_dur=5.2):
    clean = (raw_text or "").strip()
    if not clean:
        return "WEBVTT\n\n"
    dur = max(1.5, float(total_dur or 5.2))
    parts = [p.strip() for p in re.split(r"\s*(?:/|\|)\s*", clean) if p.strip()]
    if len(parts) <= 1:
        return f"WEBVTT\n\n00:00:00.000 --> {_format_vtt_ts(dur + 0.5)}\n{clean}\n"
    weights = [max(4, len(p)) for p in parts]
    w_sum = float(sum(weights))
    cursor = 0.0
    lines = ["WEBVTT", ""]
    for idx, txt in enumerate(parts):
        seg = dur * (weights[idx] / w_sum)
        end_t = (dur + 0.5) if idx == len(parts) - 1 else max(cursor + 0.2, cursor + seg - 0.04)
        lines.append(f"{_format_vtt_ts(cursor)} --> {_format_vtt_ts(end_t)}")
        lines.append(txt)
        lines.append("")
        cursor += seg
    return "\n".join(lines)


def safe_filename(name):
    return (
        isinstance(name, str)
        and bool(name)
        and "/" not in name
        and "\\" not in name
        and ".." not in name
    )


def resolve_ref_image_path(filename):
    """角色参考图路径解析：演员库受保护目录优先，其次旧版 outputs/images（新旧项目 100% 互通）。"""
    fn = str(filename or "").strip()
    if not safe_filename(fn):
        return ""
    for d in (config.ACTOR_DIR, config.OUT_DIR):
        cand = os.path.join(d, fn)
        if os.path.isfile(cand):
            return cand
    return ""


def resolve_ref_audio_path(filename):
    """角色参考原声路径解析：演员库受保护目录优先，其次旧版 outputs/audio。"""
    fn = str(filename or "").strip()
    if not safe_filename(fn):
        return ""
    for d in (config.ACTOR_DIR, config.AUDIO_DIR):
        cand = os.path.join(d, fn)
        if os.path.isfile(cand):
            return cand
    return ""


def studio_asset_url(kind, filename):
    fn = str(filename or "").strip()
    if not fn:
        return ""
    return f"/studio-assets/{kind}/{urllib.parse.quote(fn)}"


def sanitize_stem(name, fallback="file", limit=32):
    stem = "".join(ch for ch in os.path.splitext(str(name or ""))[0] if ch.isalnum() or ch in ("-", "_"))
    return stem[:limit] or fallback


def decode_base64_payload(raw):
    """支持纯 base64 或 data:URL；返回 (bytes, ext_hint)。"""
    text = str(raw or "").strip()
    ext_hint = ""
    m = re.match(r"^data:([\w/+.-]+);base64,(.*)$", text, flags=re.S)
    if m:
        mime = m.group(1).lower()
        text = m.group(2)
        ext_hint = {
            "image/png": ".png", "image/jpeg": ".jpg", "image/jpg": ".jpg", "image/webp": ".webp",
            "audio/wav": ".wav", "audio/x-wav": ".wav", "audio/wave": ".wav", "audio/mpeg": ".mp3",
        }.get(mime, "")
    return base64.b64decode(text), ext_hint


def normalize_size(width, height):
    if isinstance(width, int) and not isinstance(width, bool) and isinstance(height, int) and not isinstance(height, bool):
        w = max(512, min(2048, width))
        h = max(512, min(2048, height))
        return w - (w % 8), h - (h % 8)
    return DEFAULT_WIDTH, DEFAULT_HEIGHT


class ApiError(Exception):
    def __init__(self, msg, code=400):
        super().__init__(msg)
        self.msg = msg
        self.code = code
