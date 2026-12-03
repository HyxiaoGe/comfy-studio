#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""健康检查与算力状态汇总。"""
import os
import time

from core.bailian_media import bailian_media_available
from core.cloud_video_client import get_cloud_video_config
from core.comfy_client import check_comfyui_health
from core.ffmpeg_composer import detect_nvenc, has_ffmpeg, has_subtitle_filter
from core.llm_client import get_llm_config, is_llm_configured
from core.oss_relay import oss_relay_available
from core.tts_client import get_tts_config
from studio import config, state
from studio.config import (
    BGM_WORKFLOW_PATH,
    KONTEXT_WORKFLOW_PATH,
    REF2V_WORKFLOW_PATH,
    VIDEO_WORKFLOW_PATH,
)
from studio.jobs import job_progress_view
from studio.state import (
    get_comfy_caps,
    resolve_h3_megapixels,
    resolve_h3_use_turbo_lora,
    current_comfy_url,
    get_store,
    job_queue,
    jobs,
    jobs_lock,
)


_probe_cache = {}


def _cached_probe(key, fn, ttl=600.0):
    """ffmpeg 能力探测每次都要起子进程，结果在进程内缓存 10 分钟。"""
    hit = _probe_cache.get(key)
    now = time.time()
    if hit and now - hit[0] < ttl:
        return hit[1]
    val = fn()
    _probe_cache[key] = (now, val)
    return val


def health():
    active_job = None
    with jobs_lock:
        for job in reversed(list(jobs.values())):
            if job["status"] == "running":
                active_job = {
                    "id": job["id"],
                    "status": job["status"],
                    "done": job["done"],
                    "total": job["total"],
                    "current_index": job["current_index"],
                    "progress": job_progress_view(job) if job.get("shot_states") is not None else None,
                }
                break
    tts_cfg = get_tts_config()
    cloud_cfg = get_cloud_video_config()
    comfy_url = current_comfy_url()
    comfy_ok = check_comfyui_health(comfy_url)
    caps = get_comfy_caps(url=comfy_url) if comfy_ok else {
        "kontext_ready": False,
        "kontext_models": {"unet": "", "clip_l": "", "t5": "", "vae": "", "turbo_lora": ""},
        "h3_ref2v_ready": False,
        "h3_ref2v_models": {"unet": "", "lora": "", "clip": "", "video_vae": "", "audio_vae": ""},
        "preferred_sdxl_ckpt": "",
        "checkpoints": [],
        "loras": [],
    }
    return {
        "workflow_loaded": os.path.exists(config.WORKFLOW_PATH),
        "kontext_workflow_loaded": os.path.exists(KONTEXT_WORKFLOW_PATH),
        "kontext_ready": caps["kontext_ready"],
        "kontext_models": caps["kontext_models"],
        "h3_ref2v_workflow_loaded": os.path.exists(REF2V_WORKFLOW_PATH),
        "h3_ref2v_ready": caps.get("h3_ref2v_ready", False),
        "h3_ref2v_models": caps.get("h3_ref2v_models", {}),
        "preferred_sdxl_ckpt": caps.get("preferred_sdxl_ckpt", ""),
        "checkpoints": caps["checkpoints"],
        "loras": caps["loras"],
        "video_workflow_loaded": os.path.exists(VIDEO_WORKFLOW_PATH),
        "bgm_workflow_loaded": os.path.exists(BGM_WORKFLOW_PATH),
        "cloud_video_configured": cloud_cfg["configured"],
        "cloud_video_provider": cloud_cfg["provider"],
        "cloud_video_models": cloud_cfg["models"],
        "comfyui": "ok" if comfy_ok else "unreachable",
        "comfyui_url": comfy_url,
        "gpu_name": caps.get("gpu_name", ""),
        "vram_gb": caps.get("vram_gb", 0.0),
        "h3_megapixels": resolve_h3_megapixels(None, caps),
        "h3_use_turbo_lora": resolve_h3_use_turbo_lora(None),
        "ffmpeg": has_ffmpeg(),
        "nvenc": _cached_probe("nvenc", detect_nvenc),
        "subtitle_filter": _cached_probe("subtitle_filter", has_subtitle_filter),
        "llm_configured": is_llm_configured(),
        "bailian_media": bailian_media_available(),
        "llm_model": get_llm_config()["model"],
        "tts_configured": tts_cfg["configured"],
        "tts_provider": tts_cfg["active_provider"],
        "tts_default_voice": tts_cfg["default_voice"],
        "tts_voices": tts_cfg["voices"],
        "db_ready": get_store() is not None,
        "queued": job_queue.qsize(),
        "jobs": len(jobs),
        "active_job": active_job,
        "gpu": gpu_status_payload(caps),
    }


def gpu_status_payload(caps=None):
    if state.gpu_mgr is None:
        return None
    c = caps if isinstance(caps, dict) else {}
    st = state.gpu_mgr.status(caps={
        "gpu_name": c.get("gpu_name", ""),
        "vram_gb": c.get("vram_gb", 0.0),
        "h3_megapixels": resolve_h3_megapixels(None, c) if c else None,
    })
    st["ossRelay"] = oss_relay_available()
    return st
