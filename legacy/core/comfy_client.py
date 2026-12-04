#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
ComfyUI 公共客户端（纯 Python 标准库）
封装 HTTP 请求、工作流节点自动识别、队列提交、历史轮询与产物下载。
"""

import json
import mimetypes
import os
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid

DEFAULT_SERVER = "http://127.0.0.1:8188"


def load_json(path):
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def http_json(method, url, payload=None, timeout=60):
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(url, data=data, method=method)
    if data is not None:
        req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", "replace")
        raise RuntimeError("HTTP %s %s 失败：%s" % (e.code, url, body[:500])) from e


def http_get_bytes(url, timeout=300, progress_cb=None, chunk_size=64 * 1024):
    """下载二进制内容；progress_cb(done_bytes, total_bytes) 用于回传进度（total 未知时为 0）。"""
    try:
        with urllib.request.urlopen(url, timeout=timeout) as resp:
            if progress_cb is None:
                return resp.read()
            try:
                total = int(resp.headers.get("Content-Length") or 0)
            except (TypeError, ValueError):
                total = 0
            parts = []
            done = 0
            progress_cb(0, total)
            while True:
                chunk = resp.read(chunk_size)
                if not chunk:
                    break
                parts.append(chunk)
                done += len(chunk)
                try:
                    progress_cb(done, total)
                except Exception:  # noqa: BLE001
                    pass
            return b"".join(parts)
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", "replace")
        raise RuntimeError("HTTP %s %s 失败：%s" % (e.code, url, body[:500])) from e


def check_comfyui_health(server=DEFAULT_SERVER, timeout=3):
    try:
        with urllib.request.urlopen(server.rstrip("/") + "/", timeout=timeout) as resp:
            return resp.status == 200
    except Exception:  # noqa: BLE001
        return False


def _pick_first_matching(items, predicates):
    for pred in predicates:
        for name in items:
            if pred(name.lower()):
                return name
    return ""


def probe_comfy_capabilities(server=DEFAULT_SERVER, timeout=4):
    """探测 ComfyUI 已安装的 Kontext / MiniMax H3 Ref2VA / SDXL / LoRA 权重文件与显卡显存，用于自动解锁工作流与原生分辨率。"""
    base = server.rstrip("/")
    empty = {
        "gpu_name": "",
        "vram_gb": 0.0,
        "recommended_h3_megapixels": 0.4,
        "kontext_ready": False,
        "kontext_models": {"unet": "", "clip_l": "", "t5": "", "vae": "", "turbo_lora": ""},
        "h3_ref2v_ready": False,
        "h3_ref2v_models": {
            "unet": "",
            "lora": "",
            "clip": "",
            "video_vae": "",
            "audio_vae": "",
        },
        "preferred_sdxl_ckpt": "",
        "checkpoints": [],
        "loras": [],
    }
    gpu_name = ""
    vram_gb = 0.0
    try:
        stats = http_json("GET", f"{base}/system_stats", timeout=timeout)
        devs = (stats or {}).get("devices") or []
        if devs and isinstance(devs[0], dict):
            raw_name = str(devs[0].get("name") or "")
            # e.g. "cuda:0 NVIDIA GeForce RTX 4090 : cudaMallocAsync"
            gpu_name = raw_name.split(" : ")[0].replace("cuda:0 ", "").strip()
            vram_total = float(devs[0].get("vram_total") or 0)
            if vram_total > 0:
                vram_gb = round(vram_total / (1024 ** 3), 1)
    except Exception:  # noqa: BLE001
        pass

    try:
        def get_list(cls_name, key):
            info = http_json("GET", f"{base}/object_info/{cls_name}", timeout=timeout)
            req = ((info.get(cls_name) or {}).get("input") or {}).get("required") or {}
            spec = req.get(key)
            if isinstance(spec, list) and spec and isinstance(spec[0], list):
                return [str(x) for x in spec[0]]
            return []

        unets = get_list("UNETLoader", "unet_name")
        dual_clips = get_list("DualCLIPLoader", "clip_name1")
        single_clips = get_list("CLIPLoader", "clip_name")
        clips = list(dict.fromkeys(dual_clips + single_clips))
        vaes = get_list("VAELoader", "vae_name")
        ckpts = get_list("CheckpointLoaderSimple", "ckpt_name")
        loras = get_list("LoraLoader", "lora_name")
    except Exception:  # noqa: BLE001
        return empty

    k_unet = _pick_first_matching(
        unets,
        [lambda s: "kontext" in s and "fp8" in s, lambda s: "kontext" in s],
    )
    k_clipl = _pick_first_matching(clips, [lambda s: "clip_l" in s])
    k_t5 = _pick_first_matching(
        clips,
        [lambda s: "t5xxl" in s and "fp8" in s, lambda s: "t5xxl" in s],
    )
    k_vae = _pick_first_matching(
        vaes,
        [lambda s: s == "ae.safetensors", lambda s: "flux" in s and "ae" in s],
    )
    k_turbo = _pick_first_matching(
        loras,
        [
            lambda s: "kontext" in s and "turbo" in s,
            lambda s: "flux" in s and "turbo" in s and "8" in s,
            lambda s: "hyper-flux" in s and "8" in s,
        ],
    )
    kontext_ready = bool(k_unet and k_clipl and k_t5 and k_vae)

    r2v_unet = _pick_first_matching(
        unets,
        [
            lambda s: "minimax_h3" in s and ("ref2v" in s or "r2v" in s) and "pruned" not in s and "int8" in s,
            lambda s: "minimax_h3" in s and ("ref2v" in s or "r2v" in s) and "pruned" not in s,
            lambda s: "minimax_h3" in s and ("ref2v" in s or "r2v" in s) and "int8" in s,
            lambda s: "minimax_h3" in s and ("ref2v" in s or "r2v" in s) and "fp8" in s,
            lambda s: "minimax_h3" in s and ("ref2v" in s or "r2v" in s),
        ],
    )
    r2v_lora = _pick_first_matching(
        loras,
        [
            lambda s: "minimax_h3" in s and ("ref2v" in s or "r2v" in s) and "turbo" in s and "v1.1" in s,
            lambda s: "minimax_h3" in s and ("ref2v" in s or "r2v" in s) and "turbo" in s,
            lambda s: "minimax_h3" in s and ("ref2v" in s or "r2v" in s),
        ],
    )
    h3_clip = _pick_first_matching(
        clips,
        [lambda s: "minimax_h3" in s and "qwen" in s, lambda s: "minimax" in s],
    )
    h3_vvae = _pick_first_matching(
        vaes,
        [
            lambda s: "minimax_h3" in s and "video" in s and "fp16" in s,
            lambda s: "minimax_h3" in s and "video" in s,
        ],
    )
    h3_avae = _pick_first_matching(
        vaes,
        [lambda s: "minimax_h3" in s and "audio" in s],
    )
    h3_ref2v_ready = bool(r2v_unet and h3_clip and h3_vvae and h3_avae)
    rec_mp = 1.0 if vram_gb >= 20.0 else 0.4

    img_ckpts = [c for c in ckpts if "ace_step" not in c.lower()]
    preferred_sdxl = _pick_first_matching(
        img_ckpts,
        [
            lambda s: "juggernaut" in s,
            lambda s: "realvis" in s,
            lambda s: "xl" in s and "base" not in s,
            lambda _s: True,
        ],
    )
    img_loras = [l for l in loras if "minimax_h3" not in l.lower()]
    return {
        "gpu_name": gpu_name,
        "vram_gb": vram_gb,
        "recommended_h3_megapixels": rec_mp,
        "kontext_ready": kontext_ready,
        "kontext_models": {
            "unet": k_unet,
            "clip_l": k_clipl,
            "t5": k_t5,
            "vae": k_vae,
            "turbo_lora": k_turbo,
        },
        "h3_ref2v_ready": h3_ref2v_ready,
        "h3_ref2v_models": {
            "unet": r2v_unet,
            "lora": r2v_lora,
            "clip": h3_clip,
            "video_vae": h3_vvae,
            "audio_vae": h3_avae,
        },
        "preferred_sdxl_ckpt": preferred_sdxl,
        "checkpoints": img_ckpts,
        "loras": img_loras,
    }


def text_key(node):
    """返回节点里存放提示词的输入字段名：优先 text，其次 prompt。"""
    inputs = node.get("inputs") or {}
    if isinstance(inputs.get("text"), str):
        return "text"
    if isinstance(inputs.get("prompt"), str):
        return "prompt"
    return None


def text_nodes(workflow):
    """返回所有 inputs 里带 str 类型 text/prompt 的节点：[(node_id, node), ...]。"""
    found = []
    for node_id, node in workflow.items():
        if not isinstance(node, dict):
            continue
        if text_key(node) is not None:
            found.append((node_id, node))
    return found


def node_title(node):
    return (node.get("_meta") or {}).get("title") or ""


def ensure_api_workflow(workflow, label="workflow"):
    if isinstance(workflow, dict) and "nodes" in workflow and "links" in workflow:
        raise RuntimeError(
            "%s 是普通保存的 workflow 格式（带 nodes/links），不是 Workflow -> Export (API) "
            "导出的 API 格式——请在 ComfyUI 里点 Workflow -> Export (API) 重新导出" % label
        )


def list_workflow_nodes(workflow):
    ensure_api_workflow(workflow)
    print("workflow 里的节点（带 * 的是能填提示词的 text/prompt 节点）：")
    for node_id in sorted(workflow, key=lambda x: (len(x), x)):
        node = workflow[node_id]
        if not isinstance(node, dict):
            continue
        inputs = node.get("inputs") or {}
        marks = []
        title = node_title(node)
        if title:
            marks.append("标题=%r" % title)
        if isinstance(inputs.get("text"), str):
            marks.append("text=%r" % (inputs["text"][:40],))
        elif isinstance(inputs.get("prompt"), str):
            marks.append("prompt=%r" % (inputs["prompt"][:40],))
        if "seed" in inputs:
            marks.append("seed")
        if "noise_seed" in inputs:
            marks.append("noise_seed")
        if "filename_prefix" in inputs:
            marks.append("filename_prefix=%r" % (inputs.get("filename_prefix"),))
        star = "*" if text_key(node) else " "
        print("  %s [%s] %-28s %s" % (star, node_id, node.get("class_type"), " ".join(marks)))


def queue_prompt(server, workflow, client_id):
    resp = http_json(
        "POST",
        server.rstrip("/") + "/prompt",
        {"prompt": workflow, "client_id": client_id},
    )
    if resp.get("node_errors"):
        raise RuntimeError(
            "ComfyUI 拒收 workflow：%s"
            % json.dumps(resp["node_errors"], ensure_ascii=False)[:800]
        )
    prompt_id = resp.get("prompt_id")
    if not prompt_id:
        raise RuntimeError("ComfyUI 没返回 prompt_id：%s" % (resp,))
    return prompt_id


def wait_history(server, prompt_id, timeout=600, poll_interval=5):
    """轮询 /history 直到任务完成，返回 history 条目。"""
    deadline = time.time() + timeout
    while True:
        hist = http_json("GET", "%s/history/%s" % (server.rstrip("/"), prompt_id))
        entry = hist.get(prompt_id)
        if entry:
            status = entry.get("status") or {}
            status_str = status.get("status_str")
            if status_str == "success" and status.get("completed"):
                return entry
            if status_str == "error":
                msgs = status.get("messages") or []
                raise RuntimeError(
                    "ComfyUI 执行报错：%s" % json.dumps(msgs, ensure_ascii=False)[:800]
                )
        if time.time() > deadline:
            raise RuntimeError("等了 %s 秒还没跑完，已超时" % timeout)
        time.sleep(poll_interval)


def delete_queued_prompts(server, prompt_ids, timeout=10):
    """从 ComfyUI 排队队列中删除尚未开始的 prompt（任务失败时清理，避免继续白跑显卡）。"""
    ids = [p for p in (prompt_ids or []) if p]
    if not ids:
        return
    try:
        http_json("POST", "%s/queue" % server.rstrip("/"), {"delete": ids}, timeout=timeout)
    except Exception:  # noqa: BLE001
        pass


def download_outputs(server, entry, out_dir, file_id, media_keys=("images",), overwrite=True, progress_cb=None):
    """从 history 条目下载生成的图片或视频文件，返回本地文件路径列表。"""
    os.makedirs(out_dir, exist_ok=True)
    if overwrite:
        for old_ext in (".mp4", ".webm", ".gif", ".png", ".jpg", ".webp", ".mp3", ".flac", ".wav"):
            old_path = os.path.join(out_dir, file_id + old_ext)
            if os.path.exists(old_path):
                os.remove(old_path)

    saved = []
    outputs = entry.get("outputs") or {}
    for node_id, node_out in outputs.items():
        for key in media_keys:
            for item in node_out.get(key) or []:
                filename = item.get("filename")
                if not filename:
                    continue
                subfolder = item.get("subfolder") or ""
                ftype = item.get("type") or "output"
                url = "%s/view?%s" % (
                    server.rstrip("/"),
                    urllib.parse.urlencode(
                        {"filename": filename, "subfolder": subfolder, "type": ftype}
                    ),
                )
                data = http_get_bytes(url, progress_cb=progress_cb)
                default_ext = (
                    ".mp3"
                    if key == "audio"
                    else (".mp4" if key in ("videos", "gifs") else ".png")
                )
                ext = os.path.splitext(filename)[1] or default_ext
                local = os.path.join(out_dir, file_id + ext)
                n = 2
                while os.path.exists(local):
                    local = os.path.join(out_dir, "%s_%d%s" % (file_id, n, ext))
                    n += 1
                with open(local, "wb") as f:
                    f.write(data)
                saved.append(local)
                print("  已保存 %s（来自节点 %s）" % (local, node_id))

    if not saved:
        raise RuntimeError("任务完成但 history 里没有输出文件——请检查 SaveImage/SaveVideo 节点")
    return saved


def upload_image(server, local_path, overwrite=True, timeout=60):
    """上传本地图片或音频文件到 ComfyUI /upload/image (input 目录)，返回 LoadImage/LoadAudio 可用的文件标识。"""
    if not local_path or not os.path.isfile(local_path):
        raise FileNotFoundError("找不到待上传参考图：%s" % local_path)
    filename = os.path.basename(local_path)
    ctype = mimetypes.guess_type(filename)[0] or "application/octet-stream"
    boundary = "----ComfyStudioBoundary%s" % uuid.uuid4().hex
    with open(local_path, "rb") as f:
        file_bytes = f.read()

    parts = [
        (
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="overwrite"\r\n\r\n'
            f"{'true' if overwrite else 'false'}\r\n"
        ).encode("utf-8"),
        (
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="type"\r\n\r\ninput\r\n'
        ).encode("utf-8"),
        (
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="image"; filename="{filename}"\r\n'
            f"Content-Type: {ctype}\r\n\r\n"
        ).encode("utf-8"),
        file_bytes,
        f"\r\n--{boundary}--\r\n".encode("utf-8"),
    ]
    body = b"".join(parts)
    url = server.rstrip("/") + "/upload/image"
    req = urllib.request.Request(url, data=body, method="POST")
    req.add_header("Content-Type", f"multipart/form-data; boundary={boundary}")
    req.add_header("Content-Length", str(len(body)))
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            res = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        err_body = e.read().decode("utf-8", "replace")
        raise RuntimeError("上传图片到 ComfyUI 失败 HTTP %s：%s" % (e.code, err_body[:400])) from e
    name = res.get("name") or filename
    subfolder = (res.get("subfolder") or "").strip("/")
    return f"{subfolder}/{name}" if subfolder else name
