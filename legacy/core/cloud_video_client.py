#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
云端 AI 视频生成客户端（纯 Python 标准库）
目前支持阿里云百炼 DashScope 通义万相（Wan 2.6）：
- wan2.6-i2v-flash / wan2.6-i2v（图生视频，支持本地图片转 Base64 Data URI 传入）
- wan2.6-t2v（文生视频）
- wan2.6-r2v-flash / wan2.6-r2v（多图参考生视频）
"""

import base64
import json
import mimetypes
import os
import time
import urllib.error
import urllib.request

from core.image_runner import map_ref_character_tokens

DASHSCOPE_VIDEO_ENDPOINT = (
    "https://dashscope.aliyuncs.com/api/v1/services/aigc/video-generation/video-synthesis"
)
DASHSCOPE_TASK_ENDPOINT = "https://dashscope.aliyuncs.com/api/v1/tasks/{task_id}"

CLOUD_VIDEO_MODELS = [
    {
        "value": "wan2.6-i2v-flash",
        "label": "万相 2.6 Flash · 极速省钱",
        "badge": "图生视频",
    },
    {
        "value": "wan2.6-i2v",
        "label": "万相 2.6 · 标准高清",
        "badge": "图生视频",
    },
    {
        "value": "wan2.6-t2v",
        "label": "万相 2.6 · 纯文生视频",
        "badge": "文生视频",
    },
    {
        "value": "wan2.6-r2v-flash",
        "label": "万相 2.6 R2V · 角色参考",
        "badge": "参考生视频",
    },
]

_SUPPORTED_CLOUD_MODELS = {m["value"] for m in CLOUD_VIDEO_MODELS} | {"wan2.6-r2v", "wan2.5-i2v-preview", "wan2.5-t2v-preview"}


def get_cloud_video_config():
    api_key = (os.environ.get("DASHSCOPE_API_KEY") or "").strip()
    endpoint = (os.environ.get("DASHSCOPE_VIDEO_ENDPOINT") or DASHSCOPE_VIDEO_ENDPOINT).strip()
    default_model = (os.environ.get("BAILIAN_VIDEO_MODEL") or "wan2.6-i2v-flash").strip()
    if default_model not in _SUPPORTED_CLOUD_MODELS:
        default_model = "wan2.6-i2v-flash"
    return {
        "configured": bool(api_key),
        "provider": "bailian" if api_key else "",
        "api_key": api_key,
        "endpoint": endpoint,
        "default_model": default_model,
        "models": CLOUD_VIDEO_MODELS,
    }


def file_to_data_uri(local_path):
    """读取本地图片并编码为 DashScope 支持的 data:<mime>;base64,... 字符串。"""
    if not local_path or not os.path.isfile(local_path):
        raise FileNotFoundError("找不到参考图片：%s" % local_path)
    ctype, _ = mimetypes.guess_type(local_path)
    if not ctype or not ctype.startswith("image/"):
        ext = os.path.splitext(local_path)[1].lower()
        ctype = {
            ".jpg": "image/jpeg",
            ".jpeg": "image/jpeg",
            ".png": "image/png",
            ".webp": "image/webp",
        }.get(ext, "image/png")
    with open(local_path, "rb") as f:
        b64 = base64.b64encode(f.read()).decode("ascii")
    return f"data:{ctype};base64,{b64}"


def _aspect_size(width, height, resolution="720P"):
    res_norm = str(resolution or "720P").strip().upper()
    is_1080 = res_norm == "1080P"
    try:
        w = int(width or 1344)
        h = int(height or 768)
    except (TypeError, ValueError):
        w, h = 1344, 768
    ratio = (w / h) if h > 0 else (16 / 9)
    if is_1080:
        table = [
            (16 / 9, "1920*1080"),
            (9 / 16, "1080*1920"),
            (1.0, "1440*1440"),
            (4 / 3, "1632*1248"),
            (3 / 4, "1248*1632"),
        ]
    else:
        table = [
            (16 / 9, "1280*720"),
            (9 / 16, "720*1280"),
            (1.0, "960*960"),
            (4 / 3, "1088*832"),
            (3 / 4, "832*1088"),
        ]
    return min(table, key=lambda item: abs(item[0] - ratio))[1]


def _http_json(method, url, headers, payload=None, timeout=60):
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(url, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        err_body = e.read().decode("utf-8", "replace")
        raise RuntimeError(f"百炼视频接口 HTTP {e.code}：{err_body[:500]}") from e
    except Exception as e:  # noqa: BLE001
        raise RuntimeError(f"调用百炼视频接口失败：{e}") from e


def _download_binary(url, out_path, timeout=180):
    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    req = urllib.request.Request(url, method="GET")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = resp.read()
    with open(out_path, "wb") as f:
        f.write(data)
    return out_path


def generate_cloud_video(
    prompt,
    out_path,
    model="wan2.6-i2v-flash",
    first_frame_path=None,
    reference_paths=None,
    ref_labels=None,
    duration=5,
    width=1344,
    height=768,
    resolution="720P",
    audio=False,
    seed=None,
    timeout=600,
    poll_interval=4,
):
    """
    提交百炼万相异步视频生成任务，轮询直至完成并下载 MP4 到 out_path。
    自动处理图生视频 / 参考生视频 / 文生视频模型路由与本地图 Base64 编码。
    """
    cfg = get_cloud_video_config()
    if not cfg["configured"]:
        raise RuntimeError("未配置 DASHSCOPE_API_KEY，无法调用百炼云端视频接口")

    clean_prompt = (prompt or "").strip()
    has_first = bool(first_frame_path and os.path.isfile(first_frame_path))
    refs = [p for p in (reference_paths or []) if p and os.path.isfile(p)]

    chosen = (model or cfg["default_model"]).strip()
    if chosen not in _SUPPORTED_CLOUD_MODELS:
        chosen = cfg["default_model"]

    # 智能回退路由：若选了图生模型但未传首帧图，自动切到参考生或文生模型避免报错
    if "i2v" in chosen and not has_first:
        chosen = "wan2.6-r2v-flash" if refs else "wan2.6-t2v"
    elif "r2v" in chosen and not refs:
        chosen = "wan2.6-i2v-flash" if has_first else "wan2.6-t2v"

    if "r2v" in chosen:
        clean_prompt = map_ref_character_tokens(
            clean_prompt, ref_labels=ref_labels, target="bailian_r2v"
        )
        if len(refs) >= 2 and "character1" not in clean_prompt.lower() and "character2" not in clean_prompt.lower():
            clean_prompt = f"character1 on the left and character2 beside them: {clean_prompt}"
        elif len(refs) == 1 and "character1" not in clean_prompt.lower():
            clean_prompt = f"character1: {clean_prompt}"

    res_norm = "1080P" if str(resolution or "").strip().upper() == "1080P" else "720P"
    try:
        dur_num = float(duration or 5)
    except (TypeError, ValueError):
        dur_num = 5.0
    # 万相 2.6 主流支持 5s / 10s 整数档位
    dur_val = 10 if dur_num >= 8 else 5

    input_obj = {"prompt": clean_prompt or "cinematic natural motion, realistic lighting"}
    params_obj = {
        "duration": dur_val,
        "prompt_extend": True,
        "watermark": False,
        "audio": bool(audio),
    }

    if "i2v" in chosen:
        input_obj["img_url"] = file_to_data_uri(first_frame_path)
        params_obj["resolution"] = res_norm
        run_mode = "i2v"
    elif "r2v" in chosen:
        input_obj["reference_urls"] = [file_to_data_uri(p) for p in refs[:5]]
        params_obj["size"] = _aspect_size(width, height, res_norm)
        run_mode = "r2v"
    else:
        params_obj["size"] = _aspect_size(width, height, res_norm)
        run_mode = "t2v"

    if isinstance(seed, int) and not isinstance(seed, bool) and seed >= 0:
        params_obj["seed"] = seed % 2147483647

    headers = {
        "Authorization": f"Bearer {cfg['api_key']}",
        "Content-Type": "application/json",
        "X-DashScope-Async": "enable",
    }
    created = _http_json(
        "POST",
        cfg["endpoint"],
        headers=headers,
        payload={"model": chosen, "input": input_obj, "parameters": params_obj},
        timeout=60,
    )
    output = created.get("output") or {}
    task_id = output.get("task_id")
    if not task_id:
        raise RuntimeError(f"百炼未返回 task_id：{json.dumps(created, ensure_ascii=False)[:400]}")

    print(f"  [百炼视频] 已提交 model={chosen} duration={dur_val}s task_id={task_id}", flush=True)
    poll_headers = {"Authorization": f"Bearer {cfg['api_key']}"}
    task_url = DASHSCOPE_TASK_ENDPOINT.format(task_id=task_id)
    deadline = time.time() + timeout
    last_status = ""
    while True:
        res = _http_json("GET", task_url, headers=poll_headers, timeout=30)
        out = res.get("output") or {}
        st = (out.get("task_status") or "").upper()
        if st != last_status:
            print(f"  [百炼视频] task_id={task_id} status={st or 'UNKNOWN'}", flush=True)
            last_status = st
        if st == "SUCCEEDED":
            video_url = out.get("video_url")
            if not video_url:
                raise RuntimeError(f"百炼任务成功但未返回 video_url：{res}")
            _download_binary(video_url, out_path, timeout=240)
            return {
                "path": out_path,
                "model": chosen,
                "task_id": task_id,
                "mode": run_mode,
                "duration": dur_val,
                "resolution": res_norm,
            }
        if st in ("FAILED", "CANCELED", "UNKNOWN"):
            code = out.get("code") or res.get("code") or ""
            msg = out.get("message") or res.get("message") or "任务失败"
            raise RuntimeError(f"百炼视频生成失败 ({code}): {msg}")
        if time.time() > deadline:
            raise RuntimeError(f"百炼视频任务 {task_id} 等待超时（>{timeout}s）")
        time.sleep(poll_interval)
