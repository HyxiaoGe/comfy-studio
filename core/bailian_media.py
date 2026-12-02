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
DEFAULT_IMAGE_MODEL = "qwen-image-3.0"  # 北京原价 ¥0.18/张、RPM 20（2.0-pro 为 ¥0.5/张、RPM 2）
DEFAULT_VOICE_MODEL = "qwen-audio-3.1-tts-flash"

PORTRAIT_SIZE = "1080*1440"

# 定妆照画风预设（参考 photoreal-short-drama-generator 与国风短剧工作流的实测写法）：
# 画风 lead 放在最前，角色「人物审美 + 服装造型」在中间，构图放最后（放前面会被长描述盖掉）。
PORTRAIT_COMPOSITION = "画面为单人半身像，正面微侧，目视前方，纯色浅灰背景，人物居中，完整露出头部和肩膀，无文字"
COMMON_NEGATIVE = "多人，两个人，文字，水印，logo，畸形手指，多余肢体，低清晰度，模糊，构图混乱，背景杂乱"
STYLE_PRESETS = {
    "bjd3d": {
        "label": "3D 精模瓷肌（推荐）",
        "lead": "高级3D精模角色形象，BJD瓷肌质感：皮肤干净无瑕，带柔和的面部高光，整体精修、梦幻、短剧化；"
                "眼睛清亮、眼神有情绪，睫毛精细，鼻梁立体，唇部有柔和高光；柔和的轮廓光勾勒发丝和肩线；"
                "不是写实照片，也不是纯动漫插画",
        "negative": "照片，真人摄影，粗糙写实皮肤，可见毛孔，蜡像僵硬，塑料感，廉价网游CG，扁平动漫脸，" + COMMON_NEGATIVE,
    },
    "anim3d": {
        "label": "3D 动画电影",
        "lead": "3D动画电影的角色设定：风格化但比例协调的角色造型，五官略微夸大而好看，柔和的次表面散射皮肤着色，"
                "柔和的全局光照与轮廓光，圆润干净的形体，温暖治愈的高品质动画电影质感，一眼看出是动画角色",
        "negative": "照片，真人，写实摄影，皮肤毛孔，粗糙，简笔画，扁平矢量，粗黑描边，" + COMMON_NEGATIVE,
    },
    "photoreal": {
        "label": "仿真人精修",
        "lead": "高级生活方式仿真人角色形象：理想化但可信的东亚面孔，精修柔滑的皮肤带细微质感，干净的眼神光，空气感柔顺发丝；"
                "大面积柔光，明亮高调，柔和的阴影过渡，暖中性、低饱和、低对比的干净色调",
        "negative": "电影胶片颗粒，电影剧照，戏剧化光影，可见毛孔，粗糙写实，纪录片感，浅景深，" + COMMON_NEGATIVE,
    },
}
DEFAULT_STYLE = "bjd3d"


def build_portrait_prompt(appearance, style=DEFAULT_STYLE, edit=False):
    """返回 (prompt, negative)。edit=True 时是「保持同一张脸换造型」的指令。"""
    preset = STYLE_PRESETS.get(style) or STYLE_PRESETS[DEFAULT_STYLE]
    text = (appearance or "").strip().rstrip("。")
    if edit:
        # 一次只改一处效果最稳：除了指定修改，其余全部保持
        body = f"以这张图为基础，保持角色的脸型、五官、肤色、年龄和画风完全不变，只修改：{text}"
    else:
        body = text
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
    def _call(p):
        data = _post(f"{cfg['base']}/aigc/multimodal-generation/generation", {
            "model": cfg["image_model"],
            "input": {"messages": [{"role": "user", "content": content}]},
            "parameters": p,
        }, cfg["api_key"])
        found = []
        for ch in (data.get("output") or {}).get("choices") or []:
            for part in ((ch.get("message") or {}).get("content") or []):
                if part.get("image"):
                    found.append(part["image"])
        if not found:
            raise RuntimeError(f"百炼没有返回图片：{json.dumps(data, ensure_ascii=False)[:300]}")
        return found

    try:
        urls = _call(params)
    except RuntimeError as e:
        # 个别模型不支持单次多张：参数校验失败时不计费，改为逐张请求（总价不变）
        if params["n"] > 1 and "InvalidParameter" in str(e):
            urls = []
            for k in range(params["n"]):
                one = dict(params, n=1)
                if "seed" in one:
                    one["seed"] = (one["seed"] + k) % 2147483647
                urls += _call(one)[:1]
        else:
            raise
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
