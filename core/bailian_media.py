#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
阿里云百炼媒体能力（纯标准库）：
- 千问图像 qwen-image-2.0 系列：文生图（定妆照候选）与参考图编辑（同一张脸换造型）
- 音色设计 voice-enrollment：用文字描述创建原创音色，同时返回一段预览音频（直接作为 H3 参考原声）

接口文档：
  https://help.aliyun.com/zh/model-studio/qwen-image-api
  https://help.aliyun.com/zh/model-studio/qwen-image-edit-api
  https://help.aliyun.com/zh/model-studio/qwen-tts-voice-design
"""

import base64
import json
import mimetypes
import os
import urllib.error
import urllib.request

DEFAULT_BASE = "https://dashscope.aliyuncs.com/api/v1/services"
DEFAULT_IMAGE_MODEL = "qwen-image-2.0-pro"
DEFAULT_VOICE_MODEL = "qwen-audio-3.1-tts-flash"

PORTRAIT_SIZE = "1080*1440"

# 定妆照画风预设：lead 放在提示词最前面（权重最高），composition 固定 H3 参考图构图，negative 排除冲突画风
PORTRAIT_COMPOSITION = "单人半身像，正面微侧，目视前方，表情自然，纯色浅灰色干净背景，人物居中，完整露出头部和肩膀"
COMMON_NEGATIVE = "多人，两个人，文字，水印，logo，畸形手指，多余肢体，低清晰度，模糊，构图混乱，背景杂乱"
STYLE_PRESETS = {
    "cartoon": {
        "label": "精致卡通（推荐）",
        "lead": "一张精致的风格化角色插画，现代 App 品牌形象和高品质头像插画的质感，柔和细腻的渐变上色与轻微的 3D 体积感，"
                "五官简洁但精致好看、比例协调，眼睛有神有高光，线条干净柔和、没有粗黑描边，皮肤是光滑细腻的柔和色调、没有毛孔纹理，"
                "干净柔和的光影，整体温和耐看、有高级感，明显是插画角色而不是真人",
        "negative": "照片，摄影，真人，写实，超写实，皮肤纹理，毛孔，3D扫描，电影剧照，影棚人像，"
                    "简笔画，剪贴画，粗黑描边，粗糙，丑陋，五官夸张，表情包，儿童画，低幼，扁平矢量图标，" + COMMON_NEGATIVE,
    },
    "guoman3d": {
        "label": "国漫 3D",
        "lead": "国产3D动画角色形象，CG渲染，精致风格化的五官，柔和的皮肤着色，立体光影，动画电影质感，非真人",
        "negative": "照片，摄影，真人，写实照片，皮肤毛孔，3D扫描，" + COMMON_NEGATIVE,
    },
    "realistic": {
        "label": "写实",
        "lead": "写实电影质感人像摄影，均匀柔和的影棚光，真实皮肤纹理，高清细节",
        "negative": "卡通，动漫，蜡像感，过度磨皮，塑料皮肤，" + COMMON_NEGATIVE,
    },
}
DEFAULT_STYLE = "cartoon"


def build_portrait_prompt(appearance, style=DEFAULT_STYLE, edit=False):
    """返回 (prompt, negative)。edit=True 时是「保持同一张脸换造型」的指令。"""
    preset = STYLE_PRESETS.get(style) or STYLE_PRESETS[DEFAULT_STYLE]
    text = (appearance or "").strip().rstrip("。")
    if edit:
        body = f"保持图中角色的脸型、五官、肤色、年龄和画风完全不变，只做以下修改：{text}"
    else:
        body = f"角色设定：{text}"
    return f"{preset['lead']}。{body}。{PORTRAIT_COMPOSITION}", preset["negative"]


def get_bailian_config(env=None):
    e = env if env is not None else os.environ
    return {
        "api_key": (e.get("DASHSCOPE_API_KEY") or "").strip(),
        "base": (e.get("DASHSCOPE_BASE_URL") or DEFAULT_BASE).strip().rstrip("/"),
        "image_model": (e.get("BAILIAN_IMAGE_MODEL") or DEFAULT_IMAGE_MODEL).strip(),
        "voice_model": (e.get("BAILIAN_VOICE_DESIGN_MODEL") or DEFAULT_VOICE_MODEL).strip(),
    }


def bailian_media_available(env=None):
    return bool(get_bailian_config(env)["api_key"])


def _post(url, body, api_key, timeout=180):
    req = urllib.request.Request(
        url,
        data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
        method="POST",
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {api_key}"},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", "replace")
        try:
            err = json.loads(raw)
            msg = f"{err.get('code') or ''} {err.get('message') or ''}".strip()
        except ValueError:
            msg = raw[:300]
        if "DataInspection" in msg or "inappropriate" in msg.lower():
            msg = f"内容审核未通过，请调整描述后重试（{msg}）"
        raise RuntimeError(f"百炼接口 HTTP {e.code}：{msg}") from e
    except Exception as e:  # noqa: BLE001
        raise RuntimeError(f"调用百炼接口失败：{e}") from e


def _file_to_data_uri(path):
    mime = mimetypes.guess_type(path)[0] or "image/png"
    with open(path, "rb") as f:
        return f"data:{mime};base64," + base64.b64encode(f.read()).decode()


def _download(url, timeout=120):
    with urllib.request.urlopen(url, timeout=timeout) as resp:
        return resp.read()


def generate_images(prompt, n=4, size=PORTRAIT_SIZE, negative_prompt="", seed=None, ref_image_paths=None,
                    prompt_extend=False, cfg=None):
    """
    文生图 / 参考图编辑（同一接口：传了 ref_image_paths 就是编辑模式，最多 3 张）。
    返回 [png_bytes, ...]。
    """
    cfg = cfg or get_bailian_config()
    if not cfg["api_key"]:
        raise RuntimeError("未配置 DASHSCOPE_API_KEY，无法调用百炼生图")
    text = (prompt or "").strip()
    if not text:
        raise ValueError("请填写画面描述")
    content = [{"image": _file_to_data_uri(p)} for p in (ref_image_paths or [])[:3]]
    content.append({"text": text})
    params = {
        "n": max(1, min(6, int(n or 1))),
        "size": size,
        "prompt_extend": bool(prompt_extend),
        "watermark": False,
    }
    if negative_prompt:
        params["negative_prompt"] = negative_prompt[:500]
    if isinstance(seed, int) and not isinstance(seed, bool):
        params["seed"] = max(0, min(2147483647, seed))
    data = _post(f"{cfg['base']}/aigc/multimodal-generation/generation", {
        "model": cfg["image_model"],
        "input": {"messages": [{"role": "user", "content": content}]},
        "parameters": params,
    }, cfg["api_key"])
    urls = []
    for ch in (data.get("output") or {}).get("choices") or []:
        for part in ((ch.get("message") or {}).get("content") or []):
            if part.get("image"):
                urls.append(part["image"])
    if not urls:
        raise RuntimeError(f"百炼没有返回图片：{json.dumps(data, ensure_ascii=False)[:300]}")
    return [_download(u) for u in urls]


def design_voice(voice_prompt, preview_text, prefix="actor", language="zh", cfg=None):
    """
    音色设计：返回 {"voice_id", "target_model", "wav": bytes}。
    预览音频即用 preview_text 合成的一段原创音色样本，可直接作为 H3 参考原声。
    """
    cfg = cfg or get_bailian_config()
    if not cfg["api_key"]:
        raise RuntimeError("未配置 DASHSCOPE_API_KEY，无法调用百炼音色设计")
    vp = (voice_prompt or "").strip()
    pt = (preview_text or "").strip()
    if not vp:
        raise ValueError("请填写声音描述")
    if not 15 <= len(pt) <= 200:
        raise ValueError("试音台词需要 15~200 个字")
    safe_prefix = "".join(ch for ch in (prefix or "actor") if ch.isascii() and ch.isalnum())[:10] or "actor"
    data = _post(f"{cfg['base']}/audio/tts/customization", {
        "model": "voice-enrollment",
        "input": {
            "action": "create_voice",
            "target_model": cfg["voice_model"],
            "voice_prompt": vp[:500],
            "preview_text": pt,
            "prefix": safe_prefix,
            "language_hints": [language or "zh"],
        },
        "parameters": {"sample_rate": 24000, "response_format": "wav"},
    }, cfg["api_key"])
    out = data.get("output") or {}
    b64 = (out.get("preview_audio") or {}).get("data") or ""
    if not out.get("voice_id") or not b64:
        raise RuntimeError(f"百炼没有返回音色：{json.dumps(data, ensure_ascii=False)[:300]}")
    return {"voice_id": out["voice_id"], "target_model": out.get("target_model") or cfg["voice_model"],
            "wav": base64.b64decode(b64)}
