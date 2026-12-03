#!/usr/bin/env python3
# -*- coding: utf-8 -*-
r"""
Comfy Studio 本地 Web 工作台与 HTTP API 服务
启动：
    D:\ComfyUI\python_embeded\python.exe server.py
"""

import argparse
import base64
import email.parser
import email.policy
import json
import mimetypes
import os
import queue
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE_DIR)

from core.asset_library import (  # noqa: E402
    compute_rms_windows,
    ensure_asset_dirs,
    extract_still_frame,
    mix_sfx_into_video,
    plan_sfx_timestamps,
    prune_staging,
    raw_backup_path,
    seed_assets,
)
from core.bailian_media import (  # noqa: E402
    DEFAULT_STYLE,
    PORTRAIT_SIZE,
    STYLE_PRESETS,
    bailian_media_available,
    build_portrait_prompt,
    get_bailian_config,
    design_voice,
    generate_images,
)
from core.bgm_runner import build_bgm_workflow  # noqa: E402
from core.cloud_video_client import (  # noqa: E402
    generate_cloud_video,
    get_cloud_video_config,
)
from core.comfy_client import (  # noqa: E402
    DEFAULT_SERVER,
    check_comfyui_health,
    delete_queued_prompts,
    download_outputs,
    load_json,
    probe_comfy_capabilities,
    queue_prompt,
    upload_image,
    wait_history,
)
from core.comfy_progress import ComfyProgressListener  # noqa: E402
from core.oss_relay import oss_relay_available, relay_download_outputs, relay_upload_input  # noqa: E402
from core.director_agent import DirectorAgent, default_tool_llm, get_agent_llm_config  # noqa: E402
from core.prompt_rules import enforce_h3_rules  # noqa: E402
from core.prompt_lib import PromptError, available_packs, normalize_packs  # noqa: E402
from core.ffmpeg_composer import (  # noqa: E402
    DEFAULT_DURATION,
    DEFAULT_FPS,
    DEFAULT_TRANSITION,
    SUPPORTED_MOTIONS,
    SUPPORTED_TRANSITIONS,
    compose_storyboard_video,
    detect_nvenc,
    ensure_even,
    extract_clean_voice_sample,
    has_ffmpeg,
    has_subtitle_filter,
    probe_media_info,
    render_subtitled_video_preview,
)
from core.gpu_manager import GpuManager  # noqa: E402
from core.image_runner import (  # noqa: E402
    DEFAULT_SEED,
    DEFAULT_TIMEOUT,
    build_image_workflow,
    build_kontext_workflow,
    pick_prompt_nodes,
)
from core.llm_client import (  # noqa: E402
    compile_shots_prompts,
    generate_narrations,
    generate_storyboard,
    get_llm_config,
    is_llm_configured,
    load_dotenv,
    suggest_bgm_tags,
)
from core.storage import StudioStorage  # noqa: E402
from core.tts_client import (  # noqa: E402
    get_tts_config,
    synthesize_speech,
)
from core.video_runner import (  # noqa: E402
    build_ref2v_workflow,
    build_video_prompt,
    build_video_workflow,
    plan_h3_shot_dialogue,
    select_shot_active_refs,
)

load_dotenv(os.path.join(BASE_DIR, ".env"))

COMFYUI = DEFAULT_SERVER  # 仅作为 local_comfyui_url 的最低优先级回退；运行时一律走 current_comfy_url()
gpu_mgr = None
WORKFLOW_PATH = os.path.join(BASE_DIR, "workflows", "sdxl_image_api.json")
KONTEXT_WORKFLOW_PATH = os.path.join(BASE_DIR, "workflows", "flux_kontext_api.json")
VIDEO_WORKFLOW_PATH = os.path.join(BASE_DIR, "workflows", "minimax_h3_video.json")
REF2V_WORKFLOW_PATH = os.path.join(BASE_DIR, "workflows", "minimax_h3_ref2v.json")
BGM_WORKFLOW_PATH = os.path.join(BASE_DIR, "workflows", "ace_step_bgm_api.json")
WEB_DIST_DIR = os.path.join(BASE_DIR, "web", "dist")
WEB_INDEX_PATH = os.path.join(BASE_DIR, "web", "index.html")
OUT_DIR = os.path.join(BASE_DIR, "outputs", "images")
VIDEO_DIR = os.path.join(BASE_DIR, "outputs", "videos")
SUB_VIDEO_CACHE_DIR = os.path.join(VIDEO_DIR, "_sub_cache")
AUDIO_DIR = os.path.join(BASE_DIR, "outputs", "audio")
TTS_DIR = os.path.join(BASE_DIR, "outputs", "tts")

mimetypes.add_type("application/javascript", ".js")
mimetypes.add_type("text/css", ".css")
mimetypes.add_type("image/svg+xml", ".svg")
COMPOSED_DIR = os.path.join(BASE_DIR, "outputs", "composed")
ASSETS_DIR = os.path.join(BASE_DIR, "outputs", "assets")
ACTOR_DIR = os.path.join(ASSETS_DIR, "actors")
SFX_DIR = os.path.join(ASSETS_DIR, "sfx")
STAGING_DIR = os.path.join(ASSETS_DIR, "_staging")
PRESETS_SFX_DIR = os.path.join(BASE_DIR, "presets", "sfx")
ACTOR_TEMPLATES_PATH = os.path.join(BASE_DIR, "presets", "actor_templates.json")
ACTOR_GENRES = ["都市", "古装", "通用", "美剧同人"]
ACTOR_ROLE_TYPES = ["男主", "女主", "反派", "配角", "长辈"]
ACTOR_PROFILE_KEYS = ("genre", "role_type", "gender", "age_group", "appearance", "voice_prompt", "voice_id", "template_id",
                      "art_style", "image_source", "signature_sfx_id")
STAGE_MAX_BYTES = 150 * 1024 * 1024
STAGE_EXTS = (
    ".mp4", ".mov", ".mkv", ".webm", ".m4v",
    ".wav", ".mp3", ".m4a", ".ogg", ".flac", ".aac",
    ".png", ".jpg", ".jpeg", ".webp",
)
DB_PATH = os.path.join(BASE_DIR, "outputs", "studio.db")
CLIENT_ID = str(uuid.uuid4())

DEFAULT_WIDTH = 1344
DEFAULT_HEIGHT = 768

jobs = {}
jobs_lock = threading.RLock()
job_queue = queue.Queue()
cloud_queue = queue.Queue()

compose_jobs = {}
compose_lock = threading.Lock()
compose_queue = queue.Queue()

store = None
store_lock = threading.Lock()

_caps_cache = {"ts": 0.0, "data": None, "url": ""}
_caps_lock = threading.Lock()


def current_comfy_url():
    """当前活跃 ComfyUI 端点（本地 3060 或 AutoDL 隧道），进程内热切零重启。"""
    if gpu_mgr is not None:
        return gpu_mgr.get_comfyui_url()
    return COMFYUI


def _invalidate_comfy_caps(_new_url=None):
    with _caps_lock:
        _caps_cache["ts"] = 0.0
        _caps_cache["data"] = None
        _caps_cache["url"] = ""


def _get_comfy_caps(force=False, url=None):
    target = (url or current_comfy_url()).rstrip("/")
    now = time.time()
    with _caps_lock:
        if (
            not force
            and _caps_cache["data"] is not None
            and _caps_cache.get("url") == target
            and (now - _caps_cache["ts"]) < 15.0
        ):
            return _caps_cache["data"]
    caps = probe_comfy_capabilities(target)
    with _caps_lock:
        _caps_cache["ts"] = time.time()
        _caps_cache["data"] = caps
        _caps_cache["url"] = target
    return caps


def _cached_caps_for_current():
    with _caps_lock:
        if _caps_cache.get("data") is not None and _caps_cache.get("url") == current_comfy_url().rstrip("/"):
            return dict(_caps_cache["data"])
    return {}


def _has_active_gpu_jobs():
    """看门狗活跃探针：存在排队/运行中的本地或隧道 ComfyUI 任务（百炼云端任务不算）。"""
    with jobs_lock:
        for j in jobs.values():
            if j.get("status") in ("queued", "running") and j.get("provider") != "bailian":
                return True
    return False


def _resolve_h3_megapixels(override_mp=None, caps=None):
    for cand in (override_mp, os.environ.get("H3_MEGAPIXELS")):
        if cand is not None and str(cand).strip() != "":
            try:
                val = float(cand)
                if 0.2 <= val <= 1.5:
                    return round(val, 2)
            except (TypeError, ValueError):
                pass
    if isinstance(caps, dict) and caps.get("recommended_h3_megapixels"):
        return float(caps["recommended_h3_megapixels"])
    return 0.4


def _resolve_h3_use_turbo_lora(override_flag=None):
    if isinstance(override_flag, bool):
        return override_flag
    env_val = (os.environ.get("H3_USE_TURBO_LORA") or "").strip().lower()
    if env_val in ("0", "false", "no", "off"):
        return False
    if env_val in ("1", "true", "yes", "on"):
        return True
    return True


def get_store():
    global store  # noqa: PLW0603
    with store_lock:
        if store is None or store.db_path != os.path.abspath(DB_PATH):
            store = StudioStorage(DB_PATH)
        return store


def _format_vtt_ts(sec):
    ms_total = max(0, int(round(float(sec or 0) * 1000)))
    hh = ms_total // 3600000
    mm = (ms_total % 3600000) // 60000
    ss = (ms_total % 60000) // 1000
    ms = ms_total % 1000
    return f"{hh:02d}:{mm:02d}:{ss:02d}.{ms:03d}"


def _build_webvtt(raw_text, total_dur=5.2):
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


def _safe_filename(name):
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
    if not _safe_filename(fn):
        return ""
    for d in (ACTOR_DIR, OUT_DIR):
        cand = os.path.join(d, fn)
        if os.path.isfile(cand):
            return cand
    return ""


def resolve_ref_audio_path(filename):
    """角色参考原声路径解析：演员库受保护目录优先，其次旧版 outputs/audio。"""
    fn = str(filename or "").strip()
    if not _safe_filename(fn):
        return ""
    for d in (ACTOR_DIR, AUDIO_DIR):
        cand = os.path.join(d, fn)
        if os.path.isfile(cand):
            return cand
    return ""


def _configure_output_paths(outputs_root):
    """统一设置所有输出 / 资产目录（支持 --outputs-dir 隔离测试环境）。"""
    global OUT_DIR, VIDEO_DIR, SUB_VIDEO_CACHE_DIR, AUDIO_DIR, TTS_DIR, COMPOSED_DIR  # noqa: PLW0603
    global ASSETS_DIR, ACTOR_DIR, SFX_DIR, STAGING_DIR  # noqa: PLW0603
    root = os.path.abspath(outputs_root)
    OUT_DIR = os.path.join(root, "images")
    VIDEO_DIR = os.path.join(root, "videos")
    SUB_VIDEO_CACHE_DIR = os.path.join(VIDEO_DIR, "_sub_cache")
    AUDIO_DIR = os.path.join(root, "audio")
    TTS_DIR = os.path.join(root, "tts")
    COMPOSED_DIR = os.path.join(root, "composed")
    ASSETS_DIR = os.path.join(root, "assets")
    ACTOR_DIR = os.path.join(ASSETS_DIR, "actors")
    SFX_DIR = os.path.join(ASSETS_DIR, "sfx")
    STAGING_DIR = os.path.join(ASSETS_DIR, "_staging")


def _studio_asset_url(kind, filename):
    fn = str(filename or "").strip()
    if not fn:
        return ""
    return f"/studio-assets/{kind}/{urllib.parse.quote(fn)}"


def _signature_sfx_view(sid):
    item = get_store().get_sfx(sid) if sid else None
    if not item or not os.path.isfile(os.path.join(SFX_DIR, item.get("filename") or "")):
        return {"signatureSfxId": sid if item else "", "signatureSfxName": "", "signatureSfxUrl": ""}
    return {"signatureSfxId": sid, "signatureSfxName": item["name"],
            "signatureSfxUrl": _studio_asset_url("sfx", item["filename"])}


def public_actor(actor):
    if not actor:
        return None
    img = actor.get("image_filename") or ""
    aud = actor.get("audio_filename") or ""
    return {
        "id": actor["id"],
        "name": actor["name"],
        "persona": actor.get("persona") or "",
        "imageFilename": img,
        "imageUrl": _studio_asset_url("actors", img) if img and resolve_ref_image_path(img) else "",
        "audioFilename": aud,
        "audioUrl": _studio_asset_url("actors", aud) if aud and resolve_ref_audio_path(aud) else "",
        "audioDuration": actor.get("audio_duration") or 0.0,
        "hasVoice": bool(aud and resolve_ref_audio_path(aud)),
        "tags": actor.get("tags") or [],
        "genre": actor.get("genre") or "",
        "roleType": actor.get("role_type") or "",
        "gender": actor.get("gender") or "",
        "ageGroup": actor.get("age_group") or "",
        "appearance": actor.get("appearance") or "",
        "voicePrompt": actor.get("voice_prompt") or "",
        "voiceId": actor.get("voice_id") or "",
        "templateId": actor.get("template_id") or "",
        "artStyle": actor.get("art_style") or "",
        "imageSource": actor.get("image_source") or "",
        **_signature_sfx_view(actor.get("signature_sfx_id") or ""),
        "createdAt": actor.get("created_at"),
        "updatedAt": actor.get("updated_at"),
    }


_LEGACY_IMAGE_MODEL = "qwen-image-2.0-pro"  # 改默认模型前生成的候选都来自它


def _staging_meta(fn):
    side = os.path.join(STAGING_DIR, str(fn) + ".json")
    if _safe_filename(str(fn)) and os.path.isfile(side):
        try:
            with open(side, "r", encoding="utf-8") as f:
                data = json.load(f)
                return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}
    return {}


def _write_staging_meta(fn, meta):
    with open(os.path.join(STAGING_DIR, fn + ".json"), "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False)


def portrait_source(filename):
    """读取候选图的来源记录（模型 / 画风 / 方式）；旧文件没有记录时按文件名与历史默认值推断。"""
    fn = str(filename or "")
    meta = _staging_meta(fn)
    if not meta.get("model"):
        m = re.search(r"(qwen-image-[\w.-]+?)(?:\.png|\.jpg|$)", fn)
        meta["model"] = m.group(1) if m else _LEGACY_IMAGE_MODEL
    style = meta.get("style") or ""
    style_label = (STYLE_PRESETS.get(style) or {}).get("label", "").replace("（推荐）", "")
    mode_label = "换造型" if meta.get("mode") == "edit" else ""
    parts = [meta["model"]] + [x for x in (style_label, mode_label) if x]
    return {"model": meta["model"], "style": style, "mode": meta.get("mode") or "create",
            "label": " · ".join(parts), "template_id": meta.get("template_id") or ""}


def _candidate_belongs(meta, template_id, actor_id):
    """
    候选归属：编辑已有演员时，只看给这个演员生成的，外加同一模板下还没归属任何演员的；
    新建时，只看同一模板（空白 = 无模板）下还没归属任何演员的。
    """
    m_actor = meta.get("actor_id") or ""
    m_tpl = meta.get("template_id") or ""
    if actor_id:
        return m_actor == actor_id or (bool(template_id) and not m_actor and m_tpl == template_id)
    return not m_actor and m_tpl == (template_id or "")


def list_portrait_candidates(limit=60, template_id="", show_all=False, actor_id=""):
    """
    列出 staging 里 7 天内生成过的 AI 定妆照候选（刷新页面也能找回，不用重新花钱生成）。
    默认只返回同一个角色模板下生成的候选（空白新建 = 无模板）；show_all=True 返回全部。
    """
    if not os.path.isdir(STAGING_DIR):
        return []
    items = []
    for fn in os.listdir(STAGING_DIR):
        if fn.startswith(("portrait_", "stylecmp_")) and fn.lower().endswith((".png", ".jpg", ".jpeg", ".webp")):
            fp = os.path.join(STAGING_DIR, fn)
            try:
                items.append((os.path.getmtime(fp), fn))
            except OSError:
                pass
    items.sort(reverse=True)
    used = {a.get("image_filename") for a in get_store().list_actors()}
    out = []
    for mt, fn in items:
        src = portrait_source(fn)
        if not show_all and not _candidate_belongs(_staging_meta(fn), template_id, actor_id):
            continue
        out.append({"filename": fn, "url": _studio_asset_url("staging", fn), "createdAt": mt, "used": fn in used,
                    "source": src["label"], "templateId": src["template_id"]})
        if len(out) >= limit:
            break
    return out


def list_voice_candidates(limit=30, template_id="", show_all=False, actor_id=""):
    """列出 staging 里 7 天内 AI 设计过的音色（试音音频 + 声音描述），按角色模板过滤。"""
    if not os.path.isdir(STAGING_DIR):
        return []
    items = []
    for fn in os.listdir(STAGING_DIR):
        if fn.startswith("voice_vd_") and fn.lower().endswith(".wav"):
            try:
                items.append((os.path.getmtime(os.path.join(STAGING_DIR, fn)), fn))
            except OSError:
                pass
    items.sort(reverse=True)
    used = {a.get("audio_filename") for a in get_store().list_actors()}
    out = []
    for mt, fn in items:
        meta = _staging_meta(fn)
        if not show_all and not _candidate_belongs(meta, template_id, actor_id):
            continue
        out.append({
            "filename": fn, "url": _studio_asset_url("staging", fn), "createdAt": mt, "used": fn in used,
            "duration": round(float(probe_media_info(os.path.join(STAGING_DIR, fn)).get("duration") or 0.0), 2),
            "voiceId": meta.get("voice_id") or "", "voicePrompt": meta.get("voice_prompt") or "",
            "previewText": meta.get("preview_text") or "",
        })
        if len(out) >= limit:
            break
    return out


_templates_cache = {"mtime": 0.0, "data": []}


def load_actor_templates():
    try:
        mt = os.path.getmtime(ACTOR_TEMPLATES_PATH)
    except OSError:
        return []
    if mt != _templates_cache["mtime"]:
        try:
            with open(ACTOR_TEMPLATES_PATH, "r", encoding="utf-8") as f:
                _templates_cache["data"] = json.load(f)
            _templates_cache["mtime"] = mt
        except (OSError, ValueError):
            return _templates_cache["data"]
    return _templates_cache["data"]


def public_sfx(item):
    if not item:
        return None
    fn = item.get("filename") or ""
    return {
        "id": item["id"],
        "name": item["name"],
        "category": item.get("category") or "prop",
        "description": item.get("description") or "",
        "filename": fn,
        "url": _studio_asset_url("sfx", fn) if fn else "",
        "duration": item.get("duration") or 0.0,
        "defaultVolume": item.get("default_volume") or 1.35,
        "exists": bool(fn and os.path.isfile(os.path.join(SFX_DIR, fn))),
        "createdAt": item.get("created_at"),
    }


def _sanitize_stem(name, fallback="file", limit=32):
    stem = "".join(ch for ch in os.path.splitext(str(name or ""))[0] if ch.isalnum() or ch in ("-", "_"))
    return stem[:limit] or fallback


def _decode_base64_payload(raw):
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


def _adopt_into_actor_dir(filename, legacy_dir):
    """把旧目录（outputs/images 或 outputs/audio）里已存在的素材复制进受保护演员库目录。"""
    fn = str(filename or "").strip()
    if not fn or not _safe_filename(fn):
        return ""
    dst = os.path.join(ACTOR_DIR, fn)
    if os.path.isfile(dst):
        return fn
    src = os.path.join(legacy_dir, fn)
    if os.path.isfile(src):
        os.makedirs(ACTOR_DIR, exist_ok=True)
        shutil.copy2(src, dst)
        return fn
    stg = os.path.join(STAGING_DIR, fn)
    if os.path.isfile(stg):
        os.makedirs(ACTOR_DIR, exist_ok=True)
        shutil.copy2(stg, dst)
        return fn
    return ""


def _find_project_shot(proj, shot_uid=None, shot_index=None):
    shots = (proj or {}).get("shots") or []
    if shot_uid:
        for idx, s in enumerate(shots):
            if isinstance(s, dict) and s.get("uid") == shot_uid:
                return idx, s
    if shot_index is not None:
        try:
            i = int(shot_index)
        except (TypeError, ValueError):
            return -1, None
        if 0 <= i < len(shots) and isinstance(shots[i], dict):
            return i, shots[i]
    return -1, None


def mix_shot_sfx(project_id, sfx_id, shot_uid=None, shot_index=None, mode="auto_avoid_speech",
                 timestamps_ms=None, volume=None):
    """
    单镜音效混音（Phase 1 核心，Agent 的 mix_shot_sfx 工具复用）：
    始终以 `<stem>__raw.mp4` 干净底片为基础重混，避免反复叠加爆音；混音后刷新字幕预览缓存。
    """
    st = get_store()
    proj = st.get_project(project_id)
    if proj is None:
        raise LookupError("找不到该项目")
    idx, shot = _find_project_shot(proj, shot_uid=shot_uid, shot_index=shot_index)
    if shot is None:
        raise LookupError("找不到该镜头")
    vfn = str(shot.get("videoFilename") or "").strip()
    if not vfn or not _safe_filename(vfn):
        raise ValueError(f"第 {idx + 1} 镜还没有生成视频，无法混音")
    vpath = os.path.join(VIDEO_DIR, vfn)
    if not os.path.isfile(vpath):
        raise FileNotFoundError(f"找不到第 {idx + 1} 镜视频文件：{vfn}")
    sfx = st.get_sfx(sfx_id)
    if sfx is None:
        raise LookupError(f"音效库中没有该音效：{sfx_id}")
    spath = os.path.join(SFX_DIR, sfx["filename"])
    if not os.path.isfile(spath):
        raise FileNotFoundError(f"音效文件缺失：{sfx['filename']}")
    try:
        vol = float(volume) if volume is not None else float(sfx.get("default_volume") or 1.55)
    except (TypeError, ValueError):
        vol = 1.55
    norm_mode = "timestamps" if str(mode or "").strip().lower() == "timestamps" else "auto_avoid_speech"
    raw_path = raw_backup_path(vpath)
    base_for_analysis = raw_path if os.path.isfile(raw_path) else vpath
    info = probe_media_info(base_for_analysis)
    if norm_mode == "timestamps":
        stamps = [int(t) for t in (timestamps_ms or []) if isinstance(t, (int, float)) and not isinstance(t, bool)]
        if not stamps:
            raise ValueError("timestamps 模式需要提供 timestamps_ms 毫秒数组")
    else:
        rms = compute_rms_windows(base_for_analysis, win_ms=100)
        stamps = plan_sfx_timestamps(rms, sfx_duration=sfx.get("duration") or 0.3,
                                     video_duration=info.get("duration") or 5.0, win_ms=100)
    res = mix_sfx_into_video(vpath, spath, stamps, volume=vol)
    new_info = probe_media_info(vpath)
    mix_meta = {
        "sfxId": sfx["id"],
        "sfxName": sfx["name"],
        "mode": norm_mode,
        "timestampsMs": res["timestamps_ms"],
        "volume": res["volume"],
        "mixedAt": time.time(),
    }
    new_ver = int(shot.get("videoVer") or 0) + 1
    st.patch_project_shot(project_id, shot["uid"], {
        "videoVer": new_ver,
        "videoHasAudio": True,
        "videoDuration": round(float(new_info.get("duration") or shot.get("videoDuration") or 0.0), 2),
        "sfxMix": mix_meta,
    })
    narr = str(shot.get("narration") or "").strip()
    if narr:
        try:
            render_subtitled_video_preview(vpath, narr, SUB_VIDEO_CACHE_DIR)
        except Exception:  # noqa: BLE001
            pass
    return {
        "ok": True,
        "shot_uid": shot["uid"],
        "shot_index": idx,
        "videoFilename": vfn,
        "videoVer": new_ver,
        "timestamps_ms": res["timestamps_ms"],
        "volume": res["volume"],
        "sfx_id": sfx["id"],
        "sfx_name": sfx["name"],
        "mode": norm_mode,
    }


def _load_fake_llm():
    """仅供冒烟测试：AGENT_FAKE_LLM=<module> 时加载假 LLM 桩（生产环境不设置该变量）。"""
    mod_name = (os.environ.get("AGENT_FAKE_LLM") or "").strip()
    if not mod_name:
        return None
    try:
        import importlib
        return importlib.import_module(mod_name)
    except Exception:  # noqa: BLE001
        return None


def compiler_available():
    return is_llm_configured() or _load_fake_llm() is not None


def project_rule_packs(project_id=None, proj=None):
    """项目启用的提示词规则包（prompts/packs/*.toml）。不存在的规则包会被忽略并打印警告，不阻断出片。"""
    if proj is None and project_id:
        proj = get_store().get_project(project_id)
    packs = []
    for p in (proj or {}).get("rule_packs") or []:
        try:
            packs.extend(normalize_packs([p]))
        except PromptError as e:
            print(f"[prompts] 项目 {(proj or {}).get('id')} 引用的规则包无效，已忽略：{e}")
    return tuple(packs)


def run_compile_shots(prefix, ref_images, shots, dialogue_mode="dialogue_en", mode="compile", rule_packs=()):
    fake = _load_fake_llm()
    llm_call = getattr(fake, "compile_llm", None) if fake else None
    return compile_shots_prompts(prefix, ref_images, shots, dialogue_mode=dialogue_mode,
                                 llm_call=llm_call, mode=mode, rule_packs=rule_packs)


def apply_compiled_to_project(project_id, compiled):
    """把编译结果写回项目镜头：英文提示词同步、promptDirty=False、秒数取 max。"""
    if not project_id:
        return
    st = get_store()
    proj = st.get_project(project_id)
    if not proj:
        return
    by_uid = {s.get("uid"): s for s in (proj.get("shots") or []) if isinstance(s, dict)}
    for c in compiled:
        cur = by_uid.get(c.get("uid"))
        if not cur:
            continue
        try:
            dur = max(float(cur.get("duration") or 0), float(c.get("recommended_duration") or 0))
        except (TypeError, ValueError):
            dur = cur.get("duration") or 5
        fields = {
            "prompt": c.get("prompt") or "",
            "videoPrompt": c.get("video_prompt") or "",
            "dialogue": c.get("dialogue") or "",
            "duration": int(dur) if float(dur).is_integer() else dur,
            "promptDirty": False,
        }
        if c.get("scene_zh"):
            fields["sceneZh"] = c["scene_zh"]
        st.patch_project_shot(project_id, c["uid"], fields)


def compile_dirty_shots(shots, prefix, ref_images, dialogue_mode, project_id=""):
    """
    自动编译钩子：对 prompt_dirty 的镜头先调编译器同步英文提示词。
    shots 为 /api/generate-video 风格的 dict（prompt / video_prompt / dialogue / scene_zh / duration / uid）。
    返回 (new_shots, compiled_list)。编译器不可用时原样返回。
    """
    dirty = [s for s in shots if s.get("prompt_dirty")]
    if not dirty or not compiler_available():
        return shots, []
    res = run_compile_shots(prefix, ref_images, dirty, dialogue_mode=dialogue_mode,
                            rule_packs=project_rule_packs(project_id))
    by_uid = {c["uid"]: c for c in res["shots"]}
    out = []
    for s in shots:
        c = by_uid.get(s.get("uid") or "")
        if s.get("prompt_dirty") and c:
            ns = dict(s)
            ns.update({
                "prompt": c["prompt"],
                "video_prompt": c["video_prompt"],
                "dialogue": c["dialogue"],
                "duration": max(float(s.get("duration") or 5), float(c["recommended_duration"])),
                "prompt_dirty": False,
            })
            out.append(ns)
        else:
            out.append(s)
    apply_compiled_to_project(project_id, res["shots"])
    return out, res["shots"]


def _normalize_size(width, height):
    if isinstance(width, int) and not isinstance(width, bool) and isinstance(height, int) and not isinstance(height, bool):
        w = max(512, min(2048, width))
        h = max(512, min(2048, height))
        return w - (w % 8), h - (h % 8)
    return DEFAULT_WIDTH, DEFAULT_HEIGHT


SHOT_STAGE_LABELS = {
    "pending": "等待中",
    "uploading": "上传参考素材",
    "queued": "显卡排队中",
    "loading": "加载模型（首镜较慢）",
    "encoding": "编码提示词与参考",
    "processing": "预处理",
    "sampling": "采样",
    "decoding": "解码视频",
    "saving": "保存视频",
    "finished": "渲染完成",
    "relaying": "云端上传 OSS",
    "downloading": "回传视频",
    "subtitling": "生成字幕预览",
    "cloud": "云端生成中",
    "done": "完成",
}
# 单镜内各阶段对应的进度区间（0~1）
_STAGE_SPAN = {
    "pending": (0.0, 0.0), "uploading": (0.0, 0.02), "queued": (0.0, 0.0), "loading": (0.02, 0.1),
    "encoding": (0.1, 0.14), "processing": (0.1, 0.14), "sampling": (0.14, 0.8), "decoding": (0.8, 0.86),
    "saving": (0.86, 0.9), "finished": (0.9, 0.9), "relaying": (0.9, 0.93), "downloading": (0.93, 0.99), "subtitling": (0.99, 0.995),
    "cloud": (0.05, 0.9), "done": (1.0, 1.0),
}


def _shot_state_view(st):
    stage = st.get("stage") or "pending"
    lo, hi = _STAGE_SPAN.get(stage, (0.0, 0.0))
    frac = 0.0
    label = SHOT_STAGE_LABELS.get(stage, stage)
    step, steps = int(st.get("step") or 0), int(st.get("steps") or 0)
    if stage == "sampling" and steps > 0:
        frac = min(1.0, step / steps)
        label = f"采样 {step}/{steps} 步"
    elif stage == "downloading":
        done_b, total_b = int(st.get("bytes_done") or 0), int(st.get("bytes_total") or 0)
        if total_b > 0:
            frac = min(1.0, done_b / total_b)
            label = f"回传视频 {done_b / 1048576:.1f}/{total_b / 1048576:.1f}MB"
        elif done_b:
            label = f"回传视频 {done_b / 1048576:.1f}MB"
    elif stage == "loading" and st.get("since"):
        label = f"{label} · {int(time.time() - st['since'])}s"
    return {"stage": stage, "label": label, "pct": round(100.0 * (lo + (hi - lo) * frac), 1)}


def _set_shot_state(job, idx, stage, **extra):
    with jobs_lock:
        states = job.setdefault("shot_states", [])
        while len(states) <= idx:
            states.append({"stage": "pending"})
        prev = states[idx]
        nxt = {"stage": stage}
        nxt.update({k: v for k, v in extra.items() if v is not None})
        nxt["since"] = prev.get("since") if prev.get("stage") == stage and prev.get("since") else time.time()
        states[idx] = nxt


def _relay_enabled(comfy):
    return gpu_mgr is not None and gpu_mgr.is_tunnel_url(comfy) and oss_relay_available()


def _note_transfer(job, text):
    if job is not None:
        with jobs_lock:
            job["transfer_note"] = text
    sys.stderr.write(f"[oss-relay] {text}\n")


def comfy_upload(comfy, local_path, job=None):
    """上传参考素材到 ComfyUI；连的是 AutoDL 隧道且配置了 OSS 时走 OSS 中转，失败回退隧道。"""
    if _relay_enabled(comfy):
        try:
            return relay_upload_input(gpu_mgr.remote_exec, local_path)
        except Exception as e:  # noqa: BLE001
            _note_transfer(job, f"OSS 上传中转失败，已回退 SSH 隧道：{e}")
    return upload_image(comfy, local_path)


def comfy_download(comfy, entry, out_dir, file_id, media_keys, job=None, idx=None):
    """从 ComfyUI 取回产物；AutoDL 隧道 + OSS 时走 云端→OSS→dev，失败回退隧道（较慢）。"""
    def _prog(d, t):
        if job is not None and idx is not None:
            _set_shot_state(job, idx, "downloading", bytes_done=d, bytes_total=t)

    def _stage(stage):
        if job is not None and idx is not None:
            _set_shot_state(job, idx, stage)

    if _relay_enabled(comfy):
        try:
            return relay_download_outputs(gpu_mgr.remote_exec, entry, out_dir, file_id, media_keys=media_keys,
                                          progress_cb=_prog, stage_cb=_stage)
        except Exception as e:  # noqa: BLE001
            _note_transfer(job, f"OSS 下载中转失败，已回退 SSH 隧道：{e}")
    if job is not None and idx is not None:
        _set_shot_state(job, idx, "downloading", bytes_done=0, bytes_total=0)
    return download_outputs(comfy, entry, out_dir, file_id, media_keys=media_keys, overwrite=True,
                            progress_cb=_prog if job is not None and idx is not None else None)


def job_progress_view(job):
    with jobs_lock:
        states = [dict(x) for x in (job.get("shot_states") or [])]
        total = int(job.get("total") or 0)
        done = int(job.get("done") or 0)
    views = [_shot_state_view(x) for x in states]
    if total <= 0:
        return {"pct": 0.0, "label": "", "shots": views}
    agg = sum(min(100.0, v["pct"]) for v in views[:total]) if views else done * 100.0
    agg = max(agg, done * 100.0)
    active = next((v for v in views if v["stage"] not in ("done", "pending", "queued")), None)
    if active is None and views and any(v["stage"] == "queued" for v in views):
        active = {"label": "显卡排队中"}
    return {"pct": round(agg / total, 1), "label": (active or {}).get("label", ""), "shots": views}


def public_job(job):
    return {
        "id": job["id"],
        "project_id": job.get("project_id") or "",
        "mode": job.get("mode") or "image",
        "status": job["status"],
        "done": job["done"],
        "total": job["total"],
        "current_index": job["current_index"],
        "width": job["width"],
        "height": job["height"],
        "seed": job.get("seed", DEFAULT_SEED),
        "results": list(job["results"]),
        "items": list(job["items"]),
        "out_dir": os.path.abspath(OUT_DIR),
        "error": job["error"],
        "progress": job_progress_view(job) if job.get("shot_states") is not None else None,
        "transfer_note": job.get("transfer_note") or "",
    }


def public_compose_job(cjob):
    fname = cjob.get("filename") or ""
    return {
        "id": cjob["id"],
        "project_id": cjob.get("project_id") or "",
        "status": cjob["status"],
        "done": cjob["done"],
        "total": cjob["total"],
        "stage": cjob["stage"],
        "filename": fname,
        "video_url": f"/composed/{fname}" if fname else "",
        "encoder": cjob["encoder"],
        "width": cjob["width"],
        "height": cjob["height"],
        "duration": cjob["duration"],
        "error": cjob["error"],
    }


def merge_prompt(prefix, prompt):
    p = (prefix or "").strip()
    s = (prompt or "").strip()
    if not p:
        return s
    if not s:
        return p
    sep = " " if p.endswith((",", ".", "!", "?", "，", "。", "！", "？")) else ", "
    return p + sep + s


def new_job(
    prompts,
    negative_prompt,
    seed,
    prefix="",
    width=DEFAULT_WIDTH,
    height=DEFAULT_HEIGHT,
    project_id="",
    shot_uids=None,
    engine="sdxl",
    ref_images=None,
):
    job_id = uuid.uuid4().hex[:12]
    w, h = _normalize_size(width, height)
    clean_uids = [u if isinstance(u, str) else "" for u in (shot_uids or [])]
    clean_refs = [
        {
            "name": str(r.get("name") or "").strip(),
            "filename": str(r.get("filename") or "").strip(),
        }
        for r in (ref_images or [])
        if isinstance(r, dict) and _safe_filename(str(r.get("filename") or "").strip())
    ]
    norm_engine = "kontext" if (engine or "").strip().lower() == "kontext" and clean_refs else "sdxl"
    # Kontext 直接使用分镜自身描述配合参考图锁定角色外貌，避免被 SDXL 通用角色前缀里的衣着/发型描述覆盖
    full_prompts = [p.strip() for p in prompts] if norm_engine == "kontext" else [merge_prompt(prefix, p) for p in prompts]
    job = {
        "id": job_id,
        "project_id": project_id or "",
        "mode": "image",
        "engine": norm_engine,
        "ref_images": clean_refs,
        "prompts": full_prompts,
        "shot_uids": clean_uids,
        "negative_prompt": negative_prompt,
        "seed": seed,
        "width": w,
        "height": h,
        "status": "queued",
        "done": 0,
        "total": len(full_prompts),
        "current_index": 0,
        "results": [],
        "items": [],
        "error": "",
    }
    with jobs_lock:
        jobs[job_id] = job
    get_store().create_job(job)
    job_queue.put(job_id)
    return job


def new_video_job(
    shots,
    seed,
    prefix="",
    width=DEFAULT_WIDTH,
    height=DEFAULT_HEIGHT,
    project_id="",
    shot_uids=None,
    provider="local",
    cloud_model="wan2.6-i2v-flash",
    resolution="720P",
    keep_audio=None,
    ref_images=None,
    megapixels=None,
    use_turbo_lora=None,
    defer_enqueue=False,
):
    job_id = uuid.uuid4().hex[:12]
    w, h = _normalize_size(width, height)
    raw_prov = (provider or "local").strip().lower()
    if raw_prov == "bailian":
        norm_provider = "bailian"
    elif raw_prov in ("local_r2v", "r2v", "ref2v"):
        norm_provider = "local_r2v"
    else:
        norm_provider = "local"

    clean_refs = []
    ref_labels = []
    char_audio_map = {}
    for idx, r in enumerate(ref_images or []):
        if not isinstance(r, dict):
            continue
        fn = str(r.get("filename") or "").strip()
        if not _safe_filename(fn):
            continue
        clean_refs.append(fn)
        char_slot = len(clean_refs)
        ref_labels.append(str(r.get("name") or f"角色{char_slot}").strip() or f"角色{char_slot}")
        if len(clean_refs) <= 5:
            afn = str(r.get("audioFilename") or r.get("audio_filename") or "").strip()
            if _safe_filename(afn) and resolve_ref_audio_path(afn):
                char_audio_map[char_slot] = afn

    norm_cmodel = (cloud_model or "wan2.6-i2v-flash").strip()
    eff_keep_audio = (
        (norm_provider != "bailian") if keep_audio is None else bool(keep_audio)
    )

    norm_shots = []
    uids = []
    all_needed_audios = []
    rule_packs = project_rule_packs(project_id)
    for idx, s in enumerate(shots):
        ff = "" if norm_provider == "local_r2v" else (s.get("first_frame_filename") or "").strip()
        try:
            dur = max(3.0, min(10.0, float(s.get("duration") or 5.0)))
        except (TypeError, ValueError):
            dur = 5.0

        if norm_provider == "bailian":
            if "r2v" in norm_cmodel or ("i2v" in norm_cmodel and not ff and clean_refs):
                target_engine = "bailian_r2v"
            elif ff:
                target_engine = "bailian_i2v"
            else:
                target_engine = "bailian_t2v"
        elif norm_provider == "local_r2v":
            target_engine = "local_r2v"
        else:
            target_engine = "local_i2v" if ff else "local_t2v"

        raw_prompt = s.get("prompt") or ""
        raw_vprompt = s.get("video_prompt") or ""
        raw_dlg = s.get("dialogue") or ""
        raw_dlg_lang = s.get("dialogue_lang") or ""
        shot_refs = list(clean_refs)
        shot_labels = list(ref_labels)
        shot_aud_map = dict(char_audio_map)
        if target_engine == "local_r2v" and clean_refs:
            (
                shot_refs,
                shot_labels,
                shot_aud_map,
                raw_prompt,
                raw_vprompt,
                raw_dlg,
            ) = select_shot_active_refs(
                clean_refs,
                ref_labels=ref_labels,
                char_audio_map=char_audio_map,
                prompt=raw_prompt,
                video_prompt=raw_vprompt,
                dialogue=raw_dlg,
            )

        shot_audio_files = []
        if target_engine == "local_r2v" and raw_dlg.strip() and shot_aud_map:
            dplan = plan_h3_shot_dialogue(
                raw_dlg,
                dialogue_lang=raw_dlg_lang,
                ref_labels=shot_labels,
                ref_count=len(shot_refs),
                char_audio_map=shot_aud_map,
            )
            shot_audio_files = list(dplan["shot_audio_filenames"])
            for af in shot_audio_files:
                if af not in all_needed_audios:
                    all_needed_audios.append(af)

        p = build_video_prompt(
            base_prompt=raw_prompt,
            video_prompt=raw_vprompt,
            motion=s.get("motion") or "",
            prefix=prefix,
            has_first_frame=bool(ff),
            target_engine=target_engine,
            ref_labels=shot_labels,
            ref_count=len(shot_refs),
            duration=dur,
            dialogue=raw_dlg,
            dialogue_lang=raw_dlg_lang,
            char_audio_map=shot_aud_map if target_engine == "local_r2v" else None,
            rule_packs=rule_packs,
        )
        uid = s.get("uid") if isinstance(s.get("uid"), str) else (
            shot_uids[idx] if shot_uids and idx < len(shot_uids) and isinstance(shot_uids[idx], str) else ""
        )
        uids.append(uid)
        norm_shots.append({
            "uid": uid,
            "prompt": p,
            "duration": dur,
            "first_frame_filename": ff,
            "ref_image_filenames": shot_refs if target_engine == "local_r2v" else [],
            "ref_audio_filenames": shot_audio_files,
        })
    job = {
        "id": job_id,
        "project_id": project_id or "",
        "mode": "video",
        "provider": norm_provider,
        "cloud_model": norm_cmodel,
        "resolution": resolution or "720P",
        "keep_audio": eff_keep_audio,
        "ref_filenames": clean_refs,
        "ref_audio_filenames": all_needed_audios,
        "ref_labels": ref_labels,
        "prompts": [s["prompt"] for s in norm_shots],
        "shot_uids": uids,
        "video_shots": norm_shots,
        "negative_prompt": "",
        "seed": seed,
        "width": w,
        "height": h,
        "megapixels": megapixels,
        "use_turbo_lora": use_turbo_lora,
        "status": "queued",
        "done": 0,
        "total": len(norm_shots),
        "current_index": 0,
        "results": [],
        "items": [],
        "error": "",
    }
    with jobs_lock:
        jobs[job_id] = job
    get_store().create_job(job)
    if defer_enqueue:
        return job
    if norm_provider == "bailian":
        cloud_queue.put(job_id)
    else:
        job_queue.put(job_id)
    return job


def new_bgm_job(
    tags,
    lyrics="[Instrumental]",
    duration=24.0,
    seed=42,
    bpm=96,
    file_id="",
    project_id="",
):
    job_id = uuid.uuid4().hex[:12]
    safe_fid = (file_id or "").strip() or f"ai_bgm_{job_id}"
    job = {
        "id": job_id,
        "project_id": project_id or "",
        "mode": "bgm",
        "prompts": [tags],
        "negative_prompt": "",
        "seed": seed,
        "width": 0,
        "height": 0,
        "tags": tags,
        "lyrics": lyrics,
        "duration": duration,
        "bpm": bpm,
        "file_id": safe_fid,
        "status": "queued",
        "done": 0,
        "total": 1,
        "current_index": 0,
        "results": [],
        "items": [],
        "error": "",
    }
    with jobs_lock:
        jobs[job_id] = job
    get_store().create_job(job)
    job_queue.put(job_id)
    return job


def new_compose_job(
    shots,
    shots_meta,
    width,
    height,
    fps,
    transition,
    transition_type="fade",
    burn_subtitles=True,
    auto_align_tts=True,
    bgm_path=None,
    bgm_volume=0.35,
    project_id="",
):
    cid = uuid.uuid4().hex[:12]
    cjob = {
        "id": cid,
        "project_id": project_id or "",
        "shots": shots,
        "shots_meta": shots_meta,
        "width": ensure_even(width, DEFAULT_WIDTH),
        "height": ensure_even(height, DEFAULT_HEIGHT),
        "fps": fps,
        "transition": transition,
        "transition_type": transition_type,
        "burn_subtitles": burn_subtitles,
        "auto_align_tts": auto_align_tts,
        "bgm_path": bgm_path,
        "bgm_volume": bgm_volume,
        "status": "queued",
        "done": 0,
        "total": len(shots) + 1,
        "stage": "排队等待合成…",
        "filename": "",
        "encoder": "",
        "duration": 0.0,
        "error": "",
    }
    with compose_lock:
        compose_jobs[cid] = cjob
    get_store().create_composition(cjob)
    compose_queue.put(cid)
    return cjob


def run_job(job_id):
    st = get_store()
    with jobs_lock:
        job = jobs[job_id]
        job["status"] = "running"
    st.update_job(job_id, status="running")
    # 单个任务全程固定使用开跑时的端点，避免中途热切流导致任务跑一半换服务器。
    # 云端 4090 只装了 H3 视频模型，生图（SDXL/Kontext）和配乐（ACE-Step）固定走本地 3060。
    comfy = current_comfy_url()
    if job.get("mode") != "video" and gpu_mgr is not None:
        comfy = gpu_mgr.local_url()
    if gpu_mgr is not None:
        gpu_mgr.touch_activity()

    if job.get("mode") == "bgm":
        with jobs_lock:
            job["current_index"] = 1
        st.update_job(job_id, current_index=1)
        template = load_json(BGM_WORKFLOW_PATH)
        fid = job.get("file_id") or f"ai_bgm_{job_id}"
        wf = build_bgm_workflow(
            template,
            tags=job.get("tags") or "",
            lyrics=job.get("lyrics") or "[Instrumental]",
            duration=job.get("duration") or 24.0,
            seed=job.get("seed", 42),
            bpm=job.get("bpm") or 96,
            filename_prefix=f"audio/{fid}",
        )
        prompt_id = queue_prompt(comfy, wf, CLIENT_ID)
        entry = wait_history(comfy, prompt_id, DEFAULT_TIMEOUT)
        saved = comfy_download(comfy, entry, AUDIO_DIR, fid, ("audio",))
        with jobs_lock:
            for p in saved:
                fname = os.path.basename(p)
                job["results"].append(fname)
                job["items"].append({
                    "filename": fname,
                    "url": f"/audio/{fname}",
                    "path": os.path.abspath(p),
                    "tags": job.get("tags") or "",
                    "duration": job.get("duration") or 24.0,
                    "bpm": job.get("bpm") or 96,
                    "seed": job.get("seed", 42),
                })
            job["done"] = 1
            results_copy = list(job["results"])
            items_copy = list(job["items"])
        st.update_job(job_id, done=1, results=results_copy, items=items_copy, status="done")
        with jobs_lock:
            job["status"] = "done"
        return

    if job.get("mode") == "video":
        video_shots = job.get("video_shots") or [
            {"prompt": p, "duration": 5.0, "first_frame_filename": ""}
            for p in (job.get("prompts") or [])
        ]
        prov = job.get("provider") or "local"
        with jobs_lock:
            job["shot_states"] = [{"stage": "pending"} for _ in video_shots]
        is_cloud = prov == "bailian"
        is_local_r2v = prov == "local_r2v"
        ref_paths = [
            resolve_ref_image_path(fn)
            for fn in (job.get("ref_filenames") or [])
            if resolve_ref_image_path(fn)
        ]
        uploaded_r2v_refs = []
        uploaded_ref_cache = {}
        uploaded_audio_cache = {}
        r2v_models = {}
        caps = _get_comfy_caps(force=is_local_r2v, url=comfy) if not is_cloud else {}
        eff_megapixels = _resolve_h3_megapixels(job.get("megapixels"), caps)
        eff_use_turbo_lora = _resolve_h3_use_turbo_lora(job.get("use_turbo_lora"))
        if is_local_r2v:
            if not ref_paths:
                raise RuntimeError("本地 H3 参考生视频（Ref2VA）需要至少在 Step 1 上传 1 张角色参考图")
            if not caps.get("h3_ref2v_ready"):
                raise RuntimeError(
                    "ComfyUI 尚未检测到 MiniMax H3 Ref2VA 权重（minimax_h3_ref2va_*.safetensors），"
                    "请下载放入 ComfyUI/models/diffusion_models/ 后刷新，或先使用「首帧图生视频 / 百炼万相」"
                )
            r2v_models = caps.get("h3_ref2v_models") or {}
            _set_shot_state(job, 0, "uploading")
            for rp in ref_paths[:5]:
                up_name = comfy_upload(comfy, rp, job)
                uploaded_r2v_refs.append(up_name)
                uploaded_ref_cache[os.path.basename(rp)] = up_name
            for afn in (job.get("ref_audio_filenames") or [])[:5]:
                ap = resolve_ref_audio_path(afn)
                if ap:
                    uploaded_audio_cache[afn] = comfy_upload(comfy, ap, job)
            template = load_json(REF2V_WORKFLOW_PATH)
        elif is_cloud:
            template = None
        else:
            template = load_json(VIDEO_WORKFLOW_PATH)

        n_shots = len(video_shots)

        def _clip(i):
            return "%s_v%02d" % (job_id, i + 1), int(job.get("seed", DEFAULT_SEED)) + i

        def _first_frame(vshot):
            ff_fname = (vshot.get("first_frame_filename") or "").strip()
            if ff_fname and _safe_filename(ff_fname) and os.path.isfile(os.path.join(OUT_DIR, ff_fname)):
                return os.path.join(OUT_DIR, ff_fname)
            return ""

        def _finish_shot(i, vshot, saved, gen_mode, clip_seed):
            with jobs_lock:
                latest_item = None
                for p in saved:
                    fname = os.path.basename(p)
                    info = probe_media_info(p)
                    job["results"].append(fname)
                    latest_item = {
                        "filename": fname,
                        "url": f"/videos/{fname}",
                        "path": os.path.abspath(p),
                        "prompt": vshot.get("prompt") or "",
                        "duration": round(info["duration"] or float(vshot.get("duration") or 5.0), 2),
                        "has_audio": bool(info["has_audio"]),
                        "mode": gen_mode,
                        "provider": prov,
                        "seed": clip_seed,
                        "width": info.get("width") or job["width"],
                        "height": info.get("height") or job["height"],
                    }
                    job["items"].append(latest_item)
                job["done"] = i + 1
                results_copy = list(job["results"])
                items_copy = list(job["items"])
            st.update_job(job_id, done=i + 1, results=results_copy, items=items_copy)
            shot_uid = vshot.get("uid") or (
                (job.get("shot_uids") or [])[i] if i < len(job.get("shot_uids") or []) else ""
            )
            if job.get("project_id") and shot_uid and latest_item:
                try:
                    proj_snap = st.get_project(job["project_id"])
                    shot_narr = ""
                    for ps in (proj_snap or {}).get("shots") or []:
                        if ps.get("uid") == shot_uid:
                            shot_narr = (ps.get("narration") or "").strip()
                            break
                    if shot_narr and latest_item.get("path"):
                        _set_shot_state(job, i, "subtitling")
                        render_subtitled_video_preview(
                            latest_item["path"], shot_narr, SUB_VIDEO_CACHE_DIR
                        )
                except Exception:  # noqa: BLE001
                    pass
                st.patch_project_shot(
                    job["project_id"],
                    shot_uid,
                    {
                        "videoFilename": latest_item["filename"],
                        "videoDuration": latest_item["duration"],
                        "videoHasAudio": latest_item["has_audio"],
                        "videoSeed": latest_item["seed"],
                        "videoMode": latest_item["mode"],
                        "useVideo": True,
                        "videoStatus": "ready",
                        "videoError": "",
                        "sfxMix": None,
                    },
                )
            _set_shot_state(job, i, "done")

        if is_cloud:
            for i, vshot in enumerate(video_shots):
                with jobs_lock:
                    job["current_index"] = i + 1
                st.update_job(job_id, current_index=i + 1)
                _set_shot_state(job, i, "cloud")
                clip_id, clip_seed = _clip(i)
                ff_local = _first_frame(vshot)
                cres = generate_cloud_video(
                    prompt=vshot.get("prompt") or "",
                    out_path=os.path.join(VIDEO_DIR, f"{clip_id}.mp4"),
                    model=job.get("cloud_model") or "wan2.6-i2v-flash",
                    first_frame_path=ff_local or None,
                    reference_paths=ref_paths,
                    ref_labels=job.get("ref_labels") or [],
                    duration=vshot.get("duration") or 5,
                    width=job["width"],
                    height=job["height"],
                    resolution=job.get("resolution") or "720P",
                    audio=job.get("keep_audio", False),
                    seed=clip_seed,
                )
                _finish_shot(i, vshot, [cres["path"]], cres.get("mode") or ("i2v" if ff_local else "t2v"), clip_seed)
            with jobs_lock:
                job["status"] = "done"
            st.update_job(job_id, status="done")
            return

        # 本地 / 隧道 ComfyUI：一次性把所有镜头提交进 ComfyUI 队列，再按顺序回收结果。
        # 回传第 i 镜视频（慢速隧道下可能要几分钟）时，显卡已经在渲染第 i+1 镜。
        listener = ComfyProgressListener(comfy, CLIENT_ID).start()
        submitted = []  # (prompt_id, gen_mode)
        try:
            for i, vshot in enumerate(video_shots):
                clip_id, clip_seed = _clip(i)
                if is_local_r2v:
                    shot_ref_names = [
                        uploaded_ref_cache[rfn]
                        for rfn in (vshot.get("ref_image_filenames") or [])
                        if rfn in uploaded_ref_cache
                    ] or uploaded_r2v_refs
                    shot_aud_names = [
                        uploaded_audio_cache[afn]
                        for afn in (vshot.get("ref_audio_filenames") or [])
                        if afn in uploaded_audio_cache
                    ]
                    wf = build_ref2v_workflow(
                        template,
                        prompt=vshot.get("prompt") or "",
                        ref_image_names=shot_ref_names,
                        ref_audio_names=shot_aud_names,
                        seed=clip_seed,
                        duration=vshot.get("duration") or 5.0,
                        width=job["width"],
                        height=job["height"],
                        filename_prefix=f"video/{clip_id}",
                        megapixels=eff_megapixels,
                        unet_name=r2v_models.get("unet"),
                        lora_name=r2v_models.get("lora"),
                        clip_name=r2v_models.get("clip"),
                        video_vae_name=r2v_models.get("video_vae"),
                        audio_vae_name=r2v_models.get("audio_vae"),
                        use_turbo_lora=eff_use_turbo_lora,
                    )
                    gen_mode = "r2v"
                else:
                    ff_local = _first_frame(vshot)
                    if ff_local:
                        _set_shot_state(job, i, "uploading")
                    first_frame_name = comfy_upload(comfy, ff_local, job) if ff_local else None
                    wf = build_video_workflow(
                        template,
                        prompt=vshot.get("prompt") or "",
                        seed=clip_seed,
                        duration=vshot.get("duration") or 5.0,
                        width=job["width"],
                        height=job["height"],
                        first_frame_name=first_frame_name,
                        filename_prefix=f"video/{clip_id}",
                        megapixels=eff_megapixels,
                        use_turbo_lora=eff_use_turbo_lora,
                    )
                    gen_mode = "i2v" if first_frame_name else "t2v"
                prompt_id = queue_prompt(comfy, wf, CLIENT_ID)
                listener.register(prompt_id, wf)
                submitted.append((prompt_id, gen_mode))
                _set_shot_state(job, i, "queued")

            for i, vshot in enumerate(video_shots):
                with jobs_lock:
                    job["current_index"] = i + 1
                st.update_job(job_id, current_index=i + 1)
                prompt_id, gen_mode = submitted[i]
                clip_id, clip_seed = _clip(i)
                stop_poll = threading.Event()

                def _poll_progress(pid=prompt_id, idx=i, ev=stop_poll):
                    while not ev.wait(1.0):
                        snap = listener.snapshot(pid)
                        if snap and snap.get("stage") not in ("queued", "finished", "error"):
                            _set_shot_state(job, idx, snap["stage"], step=snap.get("step"),
                                            steps=snap.get("steps"))

                poller = threading.Thread(target=_poll_progress, daemon=True)
                poller.start()
                try:
                    entry = wait_history(comfy, prompt_id, timeout=max(DEFAULT_TIMEOUT, 1800), poll_interval=3)
                finally:
                    stop_poll.set()
                saved = comfy_download(comfy, entry, VIDEO_DIR, clip_id,
                                       ("videos", "gifs", "images"), job=job, idx=i)
                _finish_shot(i, vshot, saved, gen_mode, clip_seed)
        except Exception:
            delete_queued_prompts(comfy, [pid for pid, _m in submitted])
            raise
        finally:
            listener.stop()

        with jobs_lock:
            job["status"] = "done"
        st.update_job(job_id, status="done")
        return

    use_kontext = (
        job.get("engine") == "kontext"
        and bool(job.get("ref_images"))
        and os.path.isfile(KONTEXT_WORKFLOW_PATH)
    )
    uploaded_ref_names = []
    uploaded_ref_labels = []
    caps_snapshot = _get_comfy_caps(force=use_kontext, url=comfy)
    if use_kontext:
        if not caps_snapshot.get("kontext_ready"):
            raise RuntimeError(
                "Windows ComfyUI 尚未检测到 FLUX.1 Kontext 模型文件，请先放好权重并重启 ComfyUI，或改用 SDXL 模式"
            )
        for idx, r in enumerate(job.get("ref_images") or []):
            r_path = resolve_ref_image_path(r["filename"])
            if r_path:
                uploaded_ref_names.append(comfy_upload(comfy, r_path, job))
                uploaded_ref_labels.append(str(r.get("name") or f"角色{idx + 1}").strip() or f"角色{idx + 1}")
        if not uploaded_ref_names:
            use_kontext = False

    if use_kontext:
        template = load_json(KONTEXT_WORKFLOW_PATH)
        pos_id = neg_id = None
    else:
        template = load_json(WORKFLOW_PATH)
        (pos_id, _pos_node), neg = pick_prompt_nodes(template)
        neg_id = neg[0] if neg is not None else None

    preferred_ckpt = (caps_snapshot or {}).get("preferred_sdxl_ckpt") or None

    for i, prompt in enumerate(job["prompts"]):
        with jobs_lock:
            job["current_index"] = i + 1
        st.update_job(job_id, current_index=i + 1)

        image_id = "%s_%02d" % (job_id, i + 1)
        if use_kontext:
            km = (caps_snapshot or {}).get("kontext_models") or {}
            wf = build_kontext_workflow(
                template,
                prompt=prompt,
                seed=job["seed"],
                width=job["width"],
                height=job["height"],
                ref_image_names=uploaded_ref_names,
                ref_labels=uploaded_ref_labels,
                filename_prefix=image_id,
                unet_name=km.get("unet"),
                clip_l_name=km.get("clip_l"),
                t5_name=km.get("t5"),
                vae_name=km.get("vae"),
                turbo_lora_name=km.get("turbo_lora"),
            )
        else:
            image = {"id": image_id, "prompt": prompt}
            wf = build_image_workflow(
                template,
                image,
                pos_id,
                neg_id,
                job["seed"],
                job["negative_prompt"],
                width=job["width"],
                height=job["height"],
                ckpt_name=preferred_ckpt,
            )
        prompt_id = queue_prompt(comfy, wf, CLIENT_ID)
        entry = wait_history(comfy, prompt_id, DEFAULT_TIMEOUT)
        saved = comfy_download(comfy, entry, OUT_DIR, image_id, ("images",))
        with jobs_lock:
            latest_item = None
            for p in saved:
                fname = os.path.basename(p)
                job["results"].append(fname)
                latest_item = {
                    "filename": fname,
                    "path": os.path.abspath(p),
                    "prompt": prompt,
                    "seed": job["seed"],
                    "width": job["width"],
                    "height": job["height"],
                }
                job["items"].append(latest_item)
            job["done"] = i + 1
            results_copy = list(job["results"])
            items_copy = list(job["items"])
        st.update_job(job_id, done=i + 1, results=results_copy, items=items_copy)
        shot_uid = (job.get("shot_uids") or [])[i] if i < len(job.get("shot_uids") or []) else ""
        if job.get("project_id") and shot_uid and latest_item:
            st.patch_project_shot(
                job["project_id"],
                shot_uid,
                {
                    "filename": latest_item["filename"],
                    "seed": latest_item["seed"],
                    "status": "ready",
                    "error": "",
                },
            )

    with jobs_lock:
        job["status"] = "done"
    st.update_job(job_id, status="done")


def run_compose_job(cid):
    st = get_store()
    with compose_lock:
        cjob = compose_jobs[cid]
        cjob["status"] = "running"
        cjob["stage"] = "准备合成运镜成片…"
    st.update_composition(cid, status="running", stage="准备合成运镜成片…")

    os.makedirs(COMPOSED_DIR, exist_ok=True)
    out_name = f"story_{cid}.mp4"
    out_path = os.path.join(COMPOSED_DIR, out_name)

    def on_progress(done, total, stage):
        with compose_lock:
            cjob["done"] = done
            cjob["total"] = total
            cjob["stage"] = stage
        st.update_composition(cid, done=done, total=total, stage=stage)

    result = compose_storyboard_video(
        cjob["shots"],
        out_path,
        width=cjob["width"],
        height=cjob["height"],
        fps=cjob["fps"],
        transition=cjob["transition"],
        transition_type=cjob.get("transition_type", "fade"),
        burn_subtitles=cjob.get("burn_subtitles", True),
        auto_align_tts=cjob.get("auto_align_tts", True),
        bgm_path=cjob.get("bgm_path"),
        bgm_volume=cjob.get("bgm_volume", 0.35),
        progress_cb=on_progress,
    )
    with compose_lock:
        cjob["status"] = "done"
        cjob["done"] = cjob["total"]
        cjob["filename"] = out_name
        cjob["encoder"] = result["encoder"]
        cjob["duration"] = result["duration"]
        cjob["stage"] = "成片导出完成"
        tot = cjob["total"]
    st.update_composition(
        cid,
        status="done",
        done=tot,
        filename=out_name,
        encoder=result["encoder"],
        duration=result["duration"],
        stage="成片导出完成",
    )


def worker():
    while True:
        job_id = job_queue.get()
        try:
            run_job(job_id)
        except Exception as e:  # noqa: BLE001
            with jobs_lock:
                job = jobs.get(job_id)
                if job is not None:
                    job["status"] = "failed"
                    job["error"] = str(e)
            get_store().update_job(job_id, status="failed", error=str(e))
        finally:
            if gpu_mgr is not None:
                gpu_mgr.touch_activity()
            job_queue.task_done()


def cloud_worker():
    """云端 API 独立并行调度线程，不阻塞本地 RTX 3060 队列。"""
    while True:
        job_id = cloud_queue.get()
        try:
            run_job(job_id)
        except Exception as e:  # noqa: BLE001
            with jobs_lock:
                job = jobs.get(job_id)
                if job is not None:
                    job["status"] = "failed"
                    job["error"] = str(e)
            get_store().update_job(job_id, status="failed", error=str(e))
        finally:
            cloud_queue.task_done()


def compose_worker():
    while True:
        cid = compose_queue.get()
        try:
            run_compose_job(cid)
        except Exception as e:  # noqa: BLE001
            with compose_lock:
                cjob = compose_jobs.get(cid)
                if cjob is not None:
                    cjob["status"] = "failed"
                    cjob["error"] = str(e)
                    cjob["stage"] = "合成失败"
            get_store().update_composition(
                cid, status="failed", error=str(e), stage="合成失败"
            )
        finally:
            compose_queue.task_done()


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
    caps = _get_comfy_caps(url=comfy_url) if comfy_ok else {
        "kontext_ready": False,
        "kontext_models": {"unet": "", "clip_l": "", "t5": "", "vae": "", "turbo_lora": ""},
        "h3_ref2v_ready": False,
        "h3_ref2v_models": {"unet": "", "lora": "", "clip": "", "video_vae": "", "audio_vae": ""},
        "preferred_sdxl_ckpt": "",
        "checkpoints": [],
        "loras": [],
    }
    return {
        "workflow_loaded": os.path.exists(WORKFLOW_PATH),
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
        "h3_megapixels": _resolve_h3_megapixels(None, caps),
        "h3_use_turbo_lora": _resolve_h3_use_turbo_lora(None),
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
    if gpu_mgr is None:
        return None
    c = caps if isinstance(caps, dict) else {}
    st = gpu_mgr.status(caps={
        "gpu_name": c.get("gpu_name", ""),
        "vram_gb": c.get("vram_gb", 0.0),
        "h3_megapixels": _resolve_h3_megapixels(None, c) if c else None,
    })
    st["ossRelay"] = oss_relay_available()
    return st


class AgentContext:
    """导演 Agent 的服务端依赖注入：所有副作用都复用现有管线函数。"""

    def get_project(self, pid):
        return get_store().get_project(pid)

    def save_project(self, proj):
        return get_store().upsert_project(proj)

    def list_actors(self):
        return [public_actor(a) for a in get_store().list_actors()]

    def list_sfx(self):
        return [public_sfx(x) for x in get_store().list_sfx()]

    def mix_sfx(self, pid, shot_index0, sfx_id, mode, timestamps_ms, volume):
        return mix_shot_sfx(pid, sfx_id, shot_index=shot_index0, mode=mode,
                            timestamps_ms=timestamps_ms, volume=volume)

    def gpu_status(self):
        return gpu_status_payload(_cached_caps_for_current()) or {"activeTarget": "local", "powerState": "off"}

    def gpu_control(self, action):
        if gpu_mgr is None:
            raise RuntimeError("算力管理器未初始化")
        if action == "switch_local":
            return gpu_mgr.switch("local")
        if action == "switch_autodl":
            return gpu_mgr.switch("autodl")
        if action == "shutdown":
            return gpu_mgr.shutdown_cloud(reason="manual")
        return self.gpu_status()

    def gpu_estimate(self, n, target, need_wake):
        if gpu_mgr is None:
            return (n * 6, 0.0)
        return gpu_mgr.estimate(n, target, need_wake)

    def generate_storyboard(self, idea, shot_count, dialogue_mode, visual_style, ref_images, mode, rule_packs=()):
        res = generate_storyboard(idea=idea, shot_count=shot_count, visual_style=visual_style,
                                  mode="video" if mode == "video" else "storyboard",
                                  ref_images=ref_images, dialogue_mode=dialogue_mode, rule_packs=rule_packs)
        return res["storyboard"]

    def compile_shots(self, prefix, ref_images, shots, dialogue_mode, rule_packs=()):
        if not compiler_available():
            raise RuntimeError("未配置大模型 Key")
        return run_compile_shots(prefix, ref_images, shots, dialogue_mode=dialogue_mode, rule_packs=rule_packs)

    def render_shots(self, pid, shot_indices0, target, need_wake):
        proj = get_store().get_project(pid)
        if not proj:
            raise LookupError("找不到该项目")
        all_shots = proj.get("shots") or []
        refs = proj.get("ref_images") or []
        if gpu_mgr is not None and not need_wake:
            st = gpu_mgr.status()
            if target == "local" and st["activeTarget"] != "local":
                gpu_mgr.switch("local")
            elif target == "autodl" and st["powerState"] == "online" and st["activeTarget"] != "autodl":
                gpu_mgr.switch("autodl")
        if refs:
            if need_wake:
                provider = "local_r2v"
            else:
                caps = _get_comfy_caps()
                provider = "local_r2v" if caps.get("h3_ref2v_ready") else "local"
        else:
            provider = "local"
        dm = proj.get("dialogue_mode") or "dialogue_en"
        lang = "zh" if dm == "dialogue_zh" else "en"
        payload = []
        for i0 in shot_indices0:
            sh = all_shots[i0]
            payload.append({
                "uid": sh.get("uid") or "",
                "prompt": (sh.get("prompt") or "").strip(),
                "video_prompt": (sh.get("videoPrompt") or "").strip(),
                "dialogue": (sh.get("dialogue") or "").strip(),
                "dialogue_lang": sh.get("dialogueLang") or lang,
                "motion": sh.get("motion") or "",
                "duration": max(3, min(10, float(sh.get("duration") or 5))),
                "first_frame_filename": "" if provider == "local_r2v" else (sh.get("filename") or ""),
                "prompt_dirty": bool(sh.get("promptDirty")),
                "scene_zh": sh.get("sceneZh") or "",
                "narration": sh.get("narration") or "",
            })
        payload, _compiled = compile_dirty_shots(payload, proj.get("prefix") or "", refs,
                                                 dm if dm != "narration" else "dialogue_en", project_id=pid)
        ref_slots = [{"slot": i + 1, "name": r.get("name")} for i, r in enumerate(refs) if isinstance(r, dict)]
        payload = [dict(s, **enforce_h3_rules(s, ref_slots, project_rule_packs(proj=proj))) for s in payload]
        base_seed = int(proj.get("seed") or DEFAULT_SEED)
        seed = (base_seed + int(time.time())) % 2147483000 + 1
        job = new_video_job(
            payload, seed=seed, prefix=proj.get("prefix") or "", width=proj.get("width"),
            height=proj.get("height"), project_id=pid, provider=provider, ref_images=refs,
            keep_audio=True, defer_enqueue=need_wake,
        )
        uids = [p["uid"] for p in payload]
        for u in uids:
            get_store().patch_project_shot(pid, u, {"videoStatus": "queued", "videoError": ""})
        if need_wake:
            def _wake_then_enqueue(job_id=job["id"]):
                ok = gpu_mgr.ensure_autodl_online() if gpu_mgr is not None else False
                if ok:
                    job_queue.put(job_id)
                    return
                err = "唤醒云端 4090 失败：" + ((gpu_mgr.boot_error if gpu_mgr else "") or "未配置 AutoDL")
                with jobs_lock:
                    if job_id in jobs:
                        jobs[job_id]["status"] = "failed"
                        jobs[job_id]["error"] = err
                get_store().update_job(job_id, status="failed", error=err)
            threading.Thread(target=_wake_then_enqueue, daemon=True).start()
        return {"job_id": job["id"], "shot_uids": uids, "provider": provider}

    def compose(self, pid, burn_subtitles, transition_type, bgm_filename):
        if not has_ffmpeg():
            raise RuntimeError("服务端未检测到 ffmpeg")
        proj = get_store().get_project(pid)
        ready = [x for x in (proj or {}).get("shots") or [] if x.get("filename") or x.get("videoFilename")]
        if not ready:
            raise ValueError("还没有可合成的镜头")
        tt = transition_type if transition_type in SUPPORTED_TRANSITIONS else "fastfade"
        data = {
            "project_id": pid,
            "shots": [{
                "filename": x.get("filename") or "",
                "video_filename": x.get("videoFilename") or "",
                "use_video": bool(x.get("videoFilename") and (x.get("useVideo") is not False or not x.get("filename"))),
                "use_video_audio": True,
                "motion": x.get("motion") or "zoom_in",
                "duration": x.get("duration") or 5,
                "narration": x.get("narration") or "",
                "tts_filename": x.get("ttsFilename") or "",
            } for x in ready],
            "width": proj.get("width"), "height": proj.get("height"), "fps": 30,
            "transition": 0 if tt == "none" else 0.18 if tt == "fastfade" else 0.5,
            "transition_type": tt, "burn_subtitles": bool(burn_subtitles), "auto_align_tts": True,
            "bgm_filename": bgm_filename or "", "bgm_volume": 0.32,
        }
        try:
            cjob = create_compose_job_from_payload(data)
        except ApiError as e:
            raise ValueError(e.msg) from e
        return {"compose_id": cjob["id"]}

    def add_message(self, pid, role, content, meta=None):
        return get_store().add_agent_message(pid, role, content, meta)

    def list_messages(self, pid):
        return get_store().list_agent_messages(pid)

    def update_message_meta(self, msg_id, meta):
        return get_store().update_agent_message_meta(msg_id, meta)


def build_director_agent():
    fake = _load_fake_llm()
    llm = getattr(fake, "agent_llm", None) if fake else None
    return DirectorAgent(AgentContext(), llm_call=llm or default_tool_llm)


def agent_available():
    fake = _load_fake_llm()
    return bool(get_agent_llm_config()["api_key"]) or bool(fake and getattr(fake, "agent_llm", None))


class ApiError(Exception):
    def __init__(self, msg, code=400):
        super().__init__(msg)
        self.msg = msg
        self.code = code


def create_compose_job_from_payload(data):
    """把前端 /api/compose 的请求体校验并转成合成任务（Agent 的 compose_final_video 复用）。"""
    raw_shots = data.get("shots")
    if not isinstance(raw_shots, list) or not raw_shots:
        raise ApiError("shots 不能为空，请先生成分镜图片", 400)
    if len(raw_shots) > 30:
        raise ApiError("单次合成最多 30 个分镜", 400)

    shots = []
    shots_meta = []
    for idx, item in enumerate(raw_shots):
        if not isinstance(item, dict):
            raise ApiError(f"第 {idx + 1} 个分镜参数格式不对", 400)

        fname = (item.get("filename") or "").strip()
        img_path = None
        if fname:
            if not _safe_filename(fname):
                raise ApiError(f"第 {idx + 1} 个分镜图片文件名不合法", 400)
            cand_img = os.path.join(OUT_DIR, fname)
            if os.path.exists(cand_img):
                img_path = cand_img

        vname = (item.get("video_filename") or "").strip()
        video_path = None
        if vname:
            if not _safe_filename(vname):
                raise ApiError(f"第 {idx + 1} 个分镜视频文件名不合法", 400)
            cand_vid = os.path.join(VIDEO_DIR, vname)
            if os.path.exists(cand_vid):
                video_path = cand_vid

        use_video = bool(item.get("use_video", bool(video_path))) and bool(video_path)
        if not use_video and not img_path:
            raise ApiError(f"第 {idx + 1} 个分镜缺少可用的图片或 AI 视频素材", 404)

        motion = (item.get("motion") or "zoom_in").strip().lower()
        if motion not in SUPPORTED_MOTIONS:
            motion = "zoom_in"
        try:
            dur = float(item.get("duration") or (5.0 if use_video else DEFAULT_DURATION))
        except (TypeError, ValueError):
            dur = 5.0 if use_video else DEFAULT_DURATION
        dur = max(1.0, min(15.0, dur))
        narration = item.get("narration") if isinstance(item.get("narration"), str) else ""
        tts_fname = item.get("tts_filename")
        tts_path = None
        if isinstance(tts_fname, str) and tts_fname.strip():
            if not _safe_filename(tts_fname.strip()):
                raise ApiError(f"第 {idx + 1} 个配音文件名不合法", 400)
            cand_tts = os.path.join(TTS_DIR, tts_fname.strip())
            if os.path.isfile(cand_tts):
                tts_path = cand_tts
        use_video_audio = bool(item.get("use_video_audio", True))
        shots.append({
            "path": img_path or "",
            "video_path": video_path or "",
            "use_video": use_video,
            "use_video_audio": use_video_audio,
            "motion": motion,
            "duration": dur,
            "narration": narration,
            "tts_path": tts_path,
        })
        shots_meta.append({
            "filename": fname if img_path else "",
            "video_filename": vname if video_path else "",
            "use_video": use_video,
            "motion": motion,
            "duration": dur,
            "narration": narration,
            "tts_filename": tts_fname.strip() if tts_path else "",
        })

    width, height = _normalize_size(data.get("width"), data.get("height"))
    try:
        fps = int(data.get("fps") or DEFAULT_FPS)
    except (TypeError, ValueError):
        fps = DEFAULT_FPS
    try:
        transition = float(
            DEFAULT_TRANSITION if data.get("transition") is None else data.get("transition")
        )
    except (TypeError, ValueError):
        transition = DEFAULT_TRANSITION
    transition_type = (data.get("transition_type") or "fade").strip().lower()
    if transition_type not in SUPPORTED_TRANSITIONS:
        transition_type = "fade"
    burn_subtitles = bool(data.get("burn_subtitles", True))
    auto_align_tts = bool(data.get("auto_align_tts", True))
    bgm_filename = data.get("bgm_filename")
    bgm_path = None
    if isinstance(bgm_filename, str) and bgm_filename.strip():
        if not _safe_filename(bgm_filename.strip()):
            raise ApiError("BGM 文件名不合法", 400)
        candidate_bgm = os.path.join(AUDIO_DIR, bgm_filename.strip())
        if not os.path.isfile(candidate_bgm):
            raise ApiError(f"找不到背景音乐：{bgm_filename}", 404)
        bgm_path = candidate_bgm
    try:
        bgm_volume = float(0.35 if data.get("bgm_volume") is None else data.get("bgm_volume"))
    except (TypeError, ValueError):
        bgm_volume = 0.35
    project_id = data.get("project_id") if isinstance(data.get("project_id"), str) else ""

    cjob = new_compose_job(
        shots,
        shots_meta,
        width,
        height,
        fps,
        transition,
        transition_type=transition_type,
        burn_subtitles=burn_subtitles,
        auto_align_tts=auto_align_tts,
        bgm_path=bgm_path,
        bgm_volume=bgm_volume,
        project_id=project_id,
    )
    return cjob


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):
        sys.stderr.write("%s - %s\n" % (self.address_string(), fmt % args))

    def _json(self, obj, code=200):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _read_json_body(self):
        length = int(self.headers.get("Content-Length") or 0)
        try:
            raw = self.rfile.read(length).decode("utf-8") if length else "{}"
            return json.loads(raw or "{}"), None
        except Exception:  # noqa: BLE001
            return None, "JSON 解析失败"

    def _file(self, path, ctype, support_range=False):
        try:
            file_size = os.path.getsize(path)
        except OSError:
            self._json({"error": "找不到文件"}, 404)
            return

        range_hdr = self.headers.get("Range") if support_range else None
        if range_hdr and range_hdr.startswith("bytes="):
            spec = range_hdr[len("bytes="):].split(",")[0].strip()
            parts = spec.split("-", 1)
            try:
                start = int(parts[0]) if parts[0] else 0
                end = int(parts[1]) if len(parts) > 1 and parts[1] else file_size - 1
            except ValueError:
                self.send_error(416)
                return
            end = min(end, file_size - 1)
            if start < 0 or start > end or start >= file_size:
                self.send_response(416)
                self.send_header("Content-Range", f"bytes */{file_size}")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            length = end - start + 1
            with open(path, "rb") as f:
                f.seek(start)
                chunk = f.read(length)
            self.send_response(206)
            self.send_header("Content-Type", ctype)
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Content-Range", f"bytes {start}-{end}/{file_size}")
            self.send_header("Content-Length", str(len(chunk)))
            self.end_headers()
            self.wfile.write(chunk)
            return

        with open(path, "rb") as f:
            body = f.read()
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        if support_range:
            self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _serve_frontend_asset(self, rel_path):
        dist_root = os.path.realpath(WEB_DIST_DIR)
        clean_rel = rel_path.lstrip("/")
        if not clean_rel:
            return False
        candidate = os.path.realpath(os.path.join(dist_root, clean_rel))
        if not candidate.startswith(dist_root + os.sep) or not os.path.isfile(candidate):
            return False
        ctype, _enc = mimetypes.guess_type(candidate)
        if candidate.endswith((".js", ".mjs")):
            ctype = "application/javascript; charset=utf-8"
        elif candidate.endswith(".css"):
            ctype = "text/css; charset=utf-8"
        self._file(candidate, ctype or "application/octet-stream")
        return True

    def do_GET(self):  # noqa: N802
        path = self.path.split("?", 1)[0]
        if path in ("/", "/index.html"):
            dist_index = os.path.join(WEB_DIST_DIR, "index.html")
            target = dist_index if os.path.isfile(dist_index) else WEB_INDEX_PATH
            self._file(target, "text/html; charset=utf-8")
        elif path == "/api/health":
            self._json(health())
        elif path == "/api/vtt":
            qs = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
            raw_text = (qs.get("text") or [""])[0].strip()
            try:
                dur = max(1.5, min(60.0, float((qs.get("dur") or ["5.2"])[0])))
            except (TypeError, ValueError):
                dur = 5.2
            vtt_body = _build_webvtt(raw_text, dur).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/vtt; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(vtt_body)))
            self.end_headers()
            self.wfile.write(vtt_body)
        elif path == "/api/jobs":
            self._json({"jobs": [public_job(j) for j in get_store().list_jobs()]})
        elif path.startswith("/api/status/"):
            job_id = path[len("/api/status/"):]
            with jobs_lock:
                job = jobs.get(job_id)
            if job is None:
                job = get_store().get_job(job_id)
            if job is None:
                self._json({"error": "没有这个任务"}, 404)
            else:
                self._json(public_job(job))
        elif path == "/api/projects":
            self._json({
                "projects": get_store().list_projects(image_dir=OUT_DIR, video_dir=VIDEO_DIR)
            })
        elif path == "/api/projects/latest":
            self._json({"project": get_store().get_latest_project()})
        elif path.startswith("/api/projects/"):
            pid = path[len("/api/projects/"):]
            proj = get_store().get_project(pid)
            if proj is None:
                self._json({"error": "找不到该项目"}, 404)
            else:
                self._json({"project": proj})
        elif path == "/api/compositions":
            self._json({
                "compositions": get_store().list_compositions(composed_dir=COMPOSED_DIR)
            })
        elif path.startswith("/api/compose/"):
            cid = path[len("/api/compose/"):]
            with compose_lock:
                cjob = compose_jobs.get(cid)
            if cjob is None:
                cjob = get_store().get_composition(cid)
            if cjob is None:
                self._json({"error": "没有这个合成任务"}, 404)
            else:
                self._json(public_compose_job(cjob))
        elif path == "/api/audio":
            os.makedirs(AUDIO_DIR, exist_ok=True)
            files = []
            for fn in sorted(os.listdir(AUDIO_DIR)):
                fp = os.path.join(AUDIO_DIR, fn)
                if os.path.isfile(fp) and fn.lower().endswith((".mp3", ".wav", ".m4a", ".ogg", ".flac")):
                    files.append({
                        "filename": fn,
                        "url": f"/audio/{fn}",
                        "size": os.path.getsize(fp),
                    })
            self._json({"files": files})
        elif path.startswith("/audio/"):
            name = path[len("/audio/"):]
            if not _safe_filename(name):
                self._json({"error": "文件名不对"}, 400)
                return
            ctype, _enc = mimetypes.guess_type(name)
            a_path = os.path.join(AUDIO_DIR, name)
            if not os.path.isfile(a_path):
                a_path = resolve_ref_audio_path(name) or a_path
            self._file(a_path, ctype or "audio/mpeg", support_range=True)
        elif path.startswith("/tts/"):
            name = path[len("/tts/"):]
            if not _safe_filename(name):
                self._json({"error": "文件名不对"}, 400)
                return
            ctype, _enc = mimetypes.guess_type(name)
            self._file(os.path.join(TTS_DIR, name), ctype or "audio/wav", support_range=True)
        elif path.startswith("/results/"):
            name = path[len("/results/"):]
            if not _safe_filename(name):
                self._json({"error": "文件名不对"}, 400)
                return
            ctype, _enc = mimetypes.guess_type(name)
            r_path = os.path.join(OUT_DIR, name)
            if not os.path.isfile(r_path):
                r_path = resolve_ref_image_path(name) or r_path
            self._file(r_path, ctype or "application/octet-stream")
        elif path.startswith("/studio-assets/"):
            self._serve_studio_asset(path[len("/studio-assets/"):])
        elif path == "/api/actors":
            self._json({"actors": [public_actor(a) for a in get_store().list_actors()]})
        elif path == "/api/actors/portrait-candidates":
            qs = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
            self._json({"candidates": list_portrait_candidates(
                template_id=(qs.get("template_id") or [""])[0],
                actor_id=(qs.get("actor_id") or [""])[0],
                show_all=(qs.get("all") or ["0"])[0] == "1")})
        elif path == "/api/actors/voice-candidates":
            qs = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
            self._json({"candidates": list_voice_candidates(
                template_id=(qs.get("template_id") or [""])[0],
                actor_id=(qs.get("actor_id") or [""])[0],
                show_all=(qs.get("all") or ["0"])[0] == "1")})
        elif path == "/api/prompt-packs":
            self._json({"packs": available_packs()})
        elif path == "/api/actor-templates":
            self._json({
                "templates": load_actor_templates(),
                "genres": ACTOR_GENRES,
                "roleTypes": ACTOR_ROLE_TYPES,
                "aiAvailable": bailian_media_available(),
                "artStyles": [{"value": k, "label": v["label"]} for k, v in STYLE_PRESETS.items()],
                "defaultArtStyle": DEFAULT_STYLE,
            })
        elif path == "/api/agent/messages":
            qs = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
            pid = (qs.get("project_id") or [""])[0].strip()
            self._json({"messages": get_store().list_agent_messages(pid) if pid else [],
                        "available": agent_available()})
        elif path == "/api/gpu/status":
            self._json(gpu_status_payload(_cached_caps_for_current()) or {"error": "算力管理器未初始化"})
        elif path == "/api/sfx":
            self._json({"sfx": [public_sfx(s) for s in get_store().list_sfx()]})
        elif path.startswith("/api/subtitled-video/"):
            name = urllib.parse.unquote(path[len("/api/subtitled-video/"):])
            if not _safe_filename(name):
                self._json({"error": "文件名不对"}, 400)
                return
            src_path = os.path.join(VIDEO_DIR, name)
            if not os.path.isfile(src_path):
                self._json({"error": "找不到视频文件"}, 404)
                return
            qs = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
            raw_text = (qs.get("text") or [""])[0].strip()[:400]
            target_path = src_path
            if raw_text:
                try:
                    target_path = render_subtitled_video_preview(
                        src_path, raw_text, SUB_VIDEO_CACHE_DIR
                    )
                except Exception:  # noqa: BLE001
                    target_path = src_path
            ctype, _enc = mimetypes.guess_type(name)
            self._file(
                target_path,
                ctype or "video/mp4",
                support_range=True,
            )
        elif path.startswith("/videos/"):
            name = path[len("/videos/"):]
            if not _safe_filename(name):
                self._json({"error": "文件名不对"}, 400)
                return
            ctype, _enc = mimetypes.guess_type(name)
            self._file(
                os.path.join(VIDEO_DIR, name),
                ctype or "video/mp4",
                support_range=True,
            )
        elif path.startswith("/composed/"):
            name = path[len("/composed/"):]
            if not _safe_filename(name):
                self._json({"error": "文件名不对"}, 400)
                return
            ctype, _enc = mimetypes.guess_type(name)
            self._file(
                os.path.join(COMPOSED_DIR, name),
                ctype or "video/mp4",
                support_range=True,
            )
        elif self._serve_frontend_asset(path):
            return
        elif (
            not path.startswith((
                "/api/", "/assets/", "/studio-assets/", "/results/", "/videos/", "/tts/", "/audio/", "/composed/",
            ))
            and "." not in os.path.basename(path)
        ):
            dist_index = os.path.join(WEB_DIST_DIR, "index.html")
            target = dist_index if os.path.isfile(dist_index) else WEB_INDEX_PATH
            self._file(target, "text/html; charset=utf-8")
        else:
            self._json({"error": "没有这个地址"}, 404)

    def do_POST(self):  # noqa: N802
        path = self.path.split("?", 1)[0]
        if path == "/api/generate":
            self._handle_generate()
        elif path == "/api/generate-video":
            self._handle_generate_video()
        elif path == "/api/compose":
            self._handle_compose()
        elif path == "/api/projects":
            self._handle_save_project()
        elif path == "/api/narration":
            self._handle_narration()
        elif path == "/api/storyboard":
            self._handle_storyboard()
        elif path == "/api/tts":
            self._handle_tts()
        elif path == "/api/bgm/generate":
            self._handle_bgm_generate()
        elif path == "/api/bgm/suggest":
            self._handle_bgm_suggest()
        elif path == "/api/upload-audio":
            self._handle_upload_binary(AUDIO_DIR, (".mp3", ".wav", ".m4a", ".ogg", ".flac"), 30 * 1024 * 1024, "/audio/")
        elif path == "/api/extract-ref-voice":
            self._handle_extract_ref_voice()
        elif path == "/api/upload-image":
            self._handle_upload_binary(OUT_DIR, (".png", ".jpg", ".jpeg", ".webp"), 20 * 1024 * 1024, "/results/")
        elif path == "/api/actors":
            self._handle_save_actor()
        elif path == "/api/actors/stage-media":
            self._handle_stage_media()
        elif path == "/api/actors/extract-from-media":
            self._handle_extract_from_media()
        elif path == "/api/actors/generate-portraits":
            self._handle_generate_portraits()
        elif path == "/api/actors/design-voice":
            self._handle_design_voice()
        elif path == "/api/sfx":
            self._handle_save_sfx()
        elif path == "/api/shots/mix-sfx":
            self._handle_mix_sfx()
        elif path == "/api/llm/compile-shots":
            self._handle_compile_shots()
        elif path == "/api/agent/chat":
            self._handle_agent_chat()
        elif path == "/api/agent/confirm-action":
            self._handle_agent_confirm()
        elif path.startswith("/api/gpu/"):
            self._handle_gpu_post(path[len("/api/gpu/"):])
        else:
            self._json({"error": "没有这个地址"}, 404)

    def do_DELETE(self):  # noqa: N802
        path = self.path.split("?", 1)[0]
        if path.startswith("/api/projects/"):
            pid = path[len("/api/projects/"):]
            if not get_store().delete_project(pid):
                self._json({"error": "找不到该项目"}, 404)
                return
            self._json({"ok": True})
        elif path.startswith("/api/compositions/"):
            cid = path[len("/api/compositions/"):]
            if not get_store().delete_composition(cid, composed_dir=COMPOSED_DIR):
                self._json({"error": "找不到该成片记录"}, 404)
                return
            self._json({"ok": True})
        elif path == "/api/agent/messages":
            qs = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
            pid = (qs.get("project_id") or [""])[0].strip()
            if not pid:
                self._json({"error": "缺少 project_id"}, 400)
                return
            self._json({"ok": True, "deleted": get_store().clear_agent_messages(pid)})
        elif path.startswith("/api/actors/"):
            aid = urllib.parse.unquote(path[len("/api/actors/"):])
            if not get_store().delete_actor(aid):
                self._json({"error": "找不到该演员"}, 404)
                return
            self._json({"ok": True})
        elif path.startswith("/api/sfx/"):
            sid = urllib.parse.unquote(path[len("/api/sfx/"):])
            st = get_store()
            item = st.get_sfx(sid)
            if item is None or not st.delete_sfx(sid):
                self._json({"error": "找不到该音效"}, 404)
                return
            fn = item.get("filename") or ""
            still_used = any(s.get("filename") == fn for s in st.list_sfx())
            if fn and _safe_filename(fn) and not still_used and fn.startswith("sfx_up_"):
                try:
                    os.remove(os.path.join(SFX_DIR, fn))
                except OSError:
                    pass
            self._json({"ok": True})
        else:
            self._json({"error": "没有这个地址"}, 404)

    # -------------------- Phase 1：剧组资产库（演员 / 音效 / 单镜混音） --------------------

    def _serve_studio_asset(self, rest):
        rest = urllib.parse.unquote(rest or "")
        kind, _sep, name = rest.partition("/")
        base = {"actors": ACTOR_DIR, "sfx": SFX_DIR, "staging": STAGING_DIR}.get(kind)
        if not base or not _safe_filename(name):
            self._json({"error": "文件名不对"}, 400)
            return
        fpath = os.path.join(base, name)
        if not os.path.isfile(fpath):
            self._json({"error": "找不到文件"}, 404)
            return
        ctype, _enc = mimetypes.guess_type(name)
        if name.lower().endswith(".wav"):
            ctype = "audio/wav"
        self._file(fpath, ctype or "application/octet-stream", support_range=True)

    def _reject_body(self, msg, code=400):
        # 未读完的请求体会污染 keep-alive 连接，出错时直接关闭连接
        self.close_connection = True
        self._json({"error": msg}, code)

    def _handle_stage_media(self):
        length = int(self.headers.get("Content-Length") or 0)
        if length <= 0 or length > STAGE_MAX_BYTES:
            self._reject_body(f"文件大小不合法（最大 {STAGE_MAX_BYTES // (1024 * 1024)} MB）", 413 if length > 0 else 400)
            return
        os.makedirs(STAGING_DIR, exist_ok=True)
        prune_staging(STAGING_DIR)
        ctype = self.headers.get("Content-Type") or ""
        out_name = ""
        out_path = ""
        if ctype.lower().startswith("multipart/form-data"):
            body = self.rfile.read(length)
            head = ("Content-Type: %s\r\nMIME-Version: 1.0\r\n\r\n" % ctype).encode("utf-8", "replace")
            try:
                msg = email.parser.BytesParser(policy=email.policy.HTTP).parsebytes(head + body)
            except Exception:  # noqa: BLE001
                self._json({"error": "multipart 解析失败"}, 400)
                return
            payload = None
            raw_name = ""
            if msg.is_multipart():
                for part in msg.iter_parts():
                    fn = part.get_filename()
                    if fn:
                        raw_name = os.path.basename(fn.strip())
                        payload = part.get_payload(decode=True) or b""
                        break
            if payload is None:
                self._json({"error": "multipart 中没有找到文件字段"}, 400)
                return
            ext = os.path.splitext(raw_name)[1].lower()
            if ext not in STAGE_EXTS:
                self._json({"error": f"不支持的媒体格式：{ext or '未知'}"}, 400)
                return
            out_name = f"stg_{_sanitize_stem(raw_name, 'media', 24)}_{uuid.uuid4().hex[:8]}{ext}"
            out_path = os.path.join(STAGING_DIR, out_name)
            with open(out_path, "wb") as f:
                f.write(payload)
        else:
            raw_name = urllib.parse.unquote(self.headers.get("X-Filename") or "media.mp4")
            raw_name = os.path.basename(raw_name.strip()) or "media.mp4"
            ext = os.path.splitext(raw_name)[1].lower()
            if ext not in STAGE_EXTS:
                self._reject_body(f"不支持的媒体格式：{ext or '未知'}")
                return
            out_name = f"stg_{_sanitize_stem(raw_name, 'media', 24)}_{uuid.uuid4().hex[:8]}{ext}"
            out_path = os.path.join(STAGING_DIR, out_name)
            remaining = length
            with open(out_path, "wb") as f:
                while remaining > 0:
                    chunk = self.rfile.read(min(1024 * 1024, remaining))
                    if not chunk:
                        break
                    f.write(chunk)
                    remaining -= len(chunk)
            if remaining > 0:
                try:
                    os.remove(out_path)
                except OSError:
                    pass
                self._reject_body("上传中断，文件不完整")
                return
        info = probe_media_info(out_path)
        self._json({
            "stagedFilename": out_name,
            "mediaUrl": _studio_asset_url("staging", out_name),
            "duration": round(float(info.get("duration") or 0.0), 3),
            "width": info.get("width") or 0,
            "height": info.get("height") or 0,
            "hasAudio": bool(info.get("has_audio")),
            "hasVideo": bool(info.get("has_video")),
        })

    def _handle_extract_from_media(self):
        data, err = self._read_json_body()
        if err or not isinstance(data, dict):
            self._json({"error": err or "参数格式不对"}, 400)
            return
        sfn = str(data.get("staged_filename") or "").strip()
        if not _safe_filename(sfn):
            self._json({"error": "staged_filename 不合法"}, 400)
            return
        src = os.path.join(STAGING_DIR, sfn)
        if not os.path.isfile(src):
            self._json({"error": "临时源文件不存在或已过期，请重新上传"}, 404)
            return
        os.makedirs(ACTOR_DIR, exist_ok=True)
        stem = _sanitize_stem(sfn.replace("stg_", "", 1), "actor", 20)
        out = {"imageFilename": "", "imageUrl": "", "audioFilename": "", "audioUrl": "", "audioDuration": 0.0}
        try:
            if data.get("extract_frame"):
                img_name = f"actor_img_{stem}_{uuid.uuid4().hex[:8]}.jpg"
                res = extract_still_frame(src, os.path.join(ACTOR_DIR, img_name), data.get("frame_sec") or 0.0)
                out.update({
                    "imageFilename": img_name,
                    "imageUrl": _studio_asset_url("actors", img_name),
                    "frameSec": res["frame_sec"],
                })
            if data.get("extract_audio"):
                aud_name = f"actor_voice_{stem}_{uuid.uuid4().hex[:8]}.wav"
                res = extract_clean_voice_sample(
                    src,
                    os.path.join(ACTOR_DIR, aud_name),
                    start_sec=data.get("audio_start_sec") or 0.0,
                    duration_sec=data.get("audio_duration_sec") or 10.0,
                    denoise=bool(data.get("denoise", True)),
                )
                out.update({
                    "audioFilename": aud_name,
                    "audioUrl": _studio_asset_url("actors", aud_name),
                    "audioDuration": res["duration"],
                })
        except Exception as e:  # noqa: BLE001
            self._json({"error": str(e)}, 400)
            return
        if not out["imageFilename"] and not out["audioFilename"]:
            self._json({"error": "请至少选择截取画面或提取原声其中一项"}, 400)
            return
        self._json(out)

    def _handle_generate_portraits(self):
        """百炼千问图像：create=按描述出定妆照候选；edit=保持同一张脸换造型。候选先放 staging，入库时再转正。"""
        data, err = self._read_json_body()
        if err or not isinstance(data, dict):
            self._json({"error": err or "参数格式不对"}, 400)
            return
        if not bailian_media_available():
            self._json({"error": "未配置 DASHSCOPE_API_KEY，无法使用 AI 生成定妆照"}, 400)
            return
        mode = "edit" if data.get("mode") == "edit" else "create"
        text = str(data.get("prompt") or "").strip()
        if not text:
            self._json({"error": "请填写外貌描述或修改要求"}, 400)
            return
        try:
            n = max(1, min(6, int(data.get("n") or 4)))
        except (TypeError, ValueError):
            n = 4
        style = str(data.get("style") or DEFAULT_STYLE)
        if style not in STYLE_PRESETS:
            style = DEFAULT_STYLE
        refs = []
        if mode == "edit":
            ref_fn = str(data.get("ref_image_filename") or "").strip()
            ref_path = resolve_ref_image_path(ref_fn) or (
                os.path.join(STAGING_DIR, ref_fn) if _safe_filename(ref_fn) and os.path.isfile(os.path.join(STAGING_DIR, ref_fn)) else ""
            )
            if not ref_path:
                self._json({"error": "换造型需要先有一张定妆照"}, 400)
                return
            refs = [ref_path]
        prompt, negative = build_portrait_prompt(text, style=style, edit=(mode == "edit"))
        try:
            blobs = generate_images(prompt, n=n, size=PORTRAIT_SIZE, negative_prompt=negative,
                                    seed=data.get("seed") if isinstance(data.get("seed"), int) else None,
                                    ref_image_paths=refs)
        except ValueError as e:
            self._json({"error": str(e)}, 400)
            return
        except Exception as e:  # noqa: BLE001
            self._json({"error": str(e)}, 502)
            return
        os.makedirs(STAGING_DIR, exist_ok=True)
        prune_staging(STAGING_DIR)
        model = get_bailian_config()["image_model"]
        out = []
        for blob in blobs:
            fn = f"portrait_{uuid.uuid4().hex[:12]}.png"
            with open(os.path.join(STAGING_DIR, fn), "wb") as f:
                f.write(blob)
            with open(os.path.join(STAGING_DIR, fn + ".json"), "w", encoding="utf-8") as f:
                json.dump({"model": model, "style": style, "mode": mode, "created_at": time.time(),
                           "template_id": str(data.get("template_id") or ""),
                           "actor_id": str(data.get("actor_id") or ""), "prompt": text}, f, ensure_ascii=False)
            out.append({"filename": fn, "url": _studio_asset_url("staging", fn), "source": portrait_source(fn)["label"]})
        self._json({"candidates": out, "mode": mode, "style": style, "model": model})

    def _handle_design_voice(self):
        """百炼音色设计：按文字描述创建原创音色，预览音频直接作为 H3 参考原声。"""
        data, err = self._read_json_body()
        if err or not isinstance(data, dict):
            self._json({"error": err or "参数格式不对"}, 400)
            return
        if not bailian_media_available():
            self._json({"error": "未配置 DASHSCOPE_API_KEY，无法使用音色设计"}, 400)
            return
        try:
            res = design_voice(data.get("voice_prompt"), data.get("preview_text"), prefix="actor")
        except ValueError as e:
            self._json({"error": str(e)}, 400)
            return
        except Exception as e:  # noqa: BLE001
            self._json({"error": str(e)}, 502)
            return
        os.makedirs(STAGING_DIR, exist_ok=True)
        fn = f"voice_vd_{uuid.uuid4().hex[:12]}.wav"
        fpath = os.path.join(STAGING_DIR, fn)
        with open(fpath, "wb") as f:
            f.write(res["wav"])
        dur = round(float(probe_media_info(fpath).get("duration") or 0.0), 2)
        _write_staging_meta(fn, {
            "voice_id": res["voice_id"], "target_model": res["target_model"],
            "voice_prompt": str(data.get("voice_prompt") or ""), "preview_text": str(data.get("preview_text") or ""),
            "template_id": str(data.get("template_id") or ""), "actor_id": str(data.get("actor_id") or ""),
            "created_at": time.time(),
        })
        self._json({
            "audioFilename": fn,
            "audioUrl": _studio_asset_url("staging", fn),
            "audioDuration": dur,
            "voiceId": res["voice_id"],
        })

    def _write_base64_asset(self, raw, prefix, allowed_exts, default_ext):
        blob, ext_hint = _decode_base64_payload(raw)
        if not blob:
            raise ValueError("上传内容为空")
        if len(blob) > 30 * 1024 * 1024:
            raise ValueError("单个文件不能超过 30MB")
        ext = ext_hint if ext_hint in allowed_exts else default_ext
        fname = f"{prefix}_{uuid.uuid4().hex[:10]}{ext}"
        os.makedirs(ACTOR_DIR, exist_ok=True)
        with open(os.path.join(ACTOR_DIR, fname), "wb") as f:
            f.write(blob)
        return fname

    def _handle_save_actor(self):
        data, err = self._read_json_body()
        if err or not isinstance(data, dict):
            self._json({"error": err or "参数格式不对"}, 400)
            return
        st = get_store()
        aid = str(data.get("id") or "").strip()
        existing = st.get_actor(aid) if aid else None
        name = str(data.get("name") if data.get("name") is not None else (existing or {}).get("name") or "").strip()
        if not name:
            self._json({"error": "请填写演员名字"}, 400)
            return
        img_fn = (existing or {}).get("image_filename") or ""
        aud_fn = (existing or {}).get("audio_filename") or ""
        aud_dur = (existing or {}).get("audio_duration") or 0.0
        try:
            if data.get("image_base64"):
                img_fn = self._write_base64_asset(data["image_base64"], "actor_img", (".png", ".jpg", ".webp"), ".png")
            elif "image_filename" in data:
                req_img = str(data.get("image_filename") or "").strip()
                img_fn = _adopt_into_actor_dir(req_img, OUT_DIR) if req_img else ""
                if req_img and not img_fn:
                    self._json({"error": f"找不到头像文件：{req_img}"}, 404)
                    return
            if data.get("audio_base64"):
                aud_fn = self._write_base64_asset(data["audio_base64"], "actor_voice", (".wav", ".mp3"), ".wav")
                aud_dur = 0.0
            elif "audio_filename" in data:
                req_aud = str(data.get("audio_filename") or "").strip()
                new_aud = _adopt_into_actor_dir(req_aud, AUDIO_DIR) if req_aud else ""
                if req_aud and not new_aud:
                    self._json({"error": f"找不到原声文件：{req_aud}"}, 404)
                    return
                if new_aud != aud_fn:
                    aud_dur = 0.0
                aud_fn = new_aud
        except (ValueError, TypeError) as e:
            self._json({"error": f"文件解码失败：{e}"}, 400)
            return
        if data.get("audio_duration") is not None:
            try:
                aud_dur = float(data.get("audio_duration") or 0.0)
            except (TypeError, ValueError):
                pass
        if aud_fn and not aud_dur:
            aud_dur = round(float(probe_media_info(os.path.join(ACTOR_DIR, aud_fn)).get("duration") or 0.0), 2)
        profile = {k: (data[k] if data.get(k) is not None else (existing or {}).get(k, "")) for k in ACTOR_PROFILE_KEYS}
        if aud_fn and aud_fn.startswith("voice_vd_") and not profile.get("voice_id"):
            profile["voice_id"] = _staging_meta(aud_fn).get("voice_id") or ""
        if img_fn != (existing or {}).get("image_filename"):
            if data.get("image_base64"):
                profile["image_source"] = "本地上传"
            elif img_fn.startswith(("portrait_", "stylecmp_")):
                profile["image_source"] = portrait_source(img_fn)["label"]
            elif img_fn.startswith("actor_img_"):
                profile["image_source"] = "影视片段截帧"
            else:
                profile["image_source"] = data.get("image_source") or "本地上传"
        actor = st.upsert_actor({
            **profile,
            "id": aid,
            "name": name,
            "persona": data.get("persona") if data.get("persona") is not None else (existing or {}).get("persona", ""),
            "image_filename": img_fn,
            "audio_filename": aud_fn,
            "audio_duration": aud_dur if aud_fn else 0.0,
            "tags": data.get("tags") if isinstance(data.get("tags"), list) else (existing or {}).get("tags", []),
        })
        # 入库时把选中的候选图 / 音色归到这个演员名下，之后编辑它时仍能在「最近生成」里看到
        for fn in (img_fn, aud_fn):
            if fn and fn.startswith(("portrait_", "voice_vd_")):
                meta = _staging_meta(fn)
                if meta and meta.get("actor_id") != actor["id"]:
                    meta["actor_id"] = actor["id"]
                    _write_staging_meta(fn, meta)
        self._json({"actor": public_actor(actor)})

    def _handle_save_sfx(self):
        st = get_store()
        ctype = (self.headers.get("Content-Type") or "").lower()
        if ctype.startswith("application/json"):
            data, err = self._read_json_body()
            if err or not isinstance(data, dict):
                self._json({"error": err or "参数格式不对"}, 400)
                return
            sid = str(data.get("id") or "").strip()
            existing = st.get_sfx(sid) if sid else None
            fn = str(data.get("filename") or (existing or {}).get("filename") or "").strip()
            if not fn or not _safe_filename(fn) or not os.path.isfile(os.path.join(SFX_DIR, fn)):
                self._json({"error": "找不到音效文件，请先上传 WAV/MP3"}, 404)
                return
            merged = dict(existing or {})
            for k in ("name", "category", "description", "default_volume"):
                if data.get(k) is not None:
                    merged[k] = data[k]
            merged.update({"id": sid, "filename": fn})
            if not merged.get("duration"):
                merged["duration"] = round(float(probe_media_info(os.path.join(SFX_DIR, fn)).get("duration") or 0.0), 3)
            self._json({"sfx": public_sfx(st.upsert_sfx(merged))})
            return
        length = int(self.headers.get("Content-Length") or 0)
        if length <= 0 or length > 30 * 1024 * 1024:
            self._reject_body("音效文件大小不合法（最大 30 MB）")
            return
        raw_name = urllib.parse.unquote(self.headers.get("X-Filename") or "sfx.wav")
        raw_name = os.path.basename(raw_name.strip()) or "sfx.wav"
        ext = os.path.splitext(raw_name)[1].lower()
        if ext not in (".wav", ".mp3", ".m4a", ".ogg", ".flac"):
            self._reject_body(f"不支持的音效格式：{ext or '未知'}")
            return
        qs = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
        body = self.rfile.read(length)
        os.makedirs(SFX_DIR, exist_ok=True)
        fname = f"sfx_up_{_sanitize_stem(raw_name, 'sfx', 24)}_{uuid.uuid4().hex[:8]}{ext}"
        fpath = os.path.join(SFX_DIR, fname)
        with open(fpath, "wb") as f:
            f.write(body)
        info = probe_media_info(fpath)
        if not info.get("has_audio") and shutil.which("ffprobe"):
            try:
                os.remove(fpath)
            except OSError:
                pass
            self._json({"error": "文件中没有可用音轨"}, 400)
            return
        try:
            vol = float((qs.get("volume") or ["1.35"])[0])
        except (TypeError, ValueError):
            vol = 1.35
        item = st.upsert_sfx({
            "name": (qs.get("name") or [""])[0].strip() or _sanitize_stem(raw_name, "新音效", 24),
            "category": (qs.get("category") or ["prop"])[0].strip() or "prop",
            "description": (qs.get("description") or [""])[0].strip(),
            "filename": fname,
            "duration": round(float(info.get("duration") or 0.0), 3),
            "default_volume": max(0.05, min(4.0, vol)),
        })
        self._json({"sfx": public_sfx(item)})

    def _handle_mix_sfx(self):
        data, err = self._read_json_body()
        if err or not isinstance(data, dict):
            self._json({"error": err or "参数格式不对"}, 400)
            return
        pid = str(data.get("project_id") or "").strip()
        sid = str(data.get("sfx_id") or "").strip()
        if not pid or not sid:
            self._json({"error": "project_id 与 sfx_id 不能为空"}, 400)
            return
        try:
            res = mix_shot_sfx(
                pid,
                sid,
                shot_uid=str(data.get("shot_uid") or "").strip() or None,
                shot_index=data.get("shot_index"),
                mode=data.get("mode") or "auto_avoid_speech",
                timestamps_ms=data.get("timestamps_ms"),
                volume=data.get("volume"),
            )
        except (LookupError, FileNotFoundError) as e:
            self._json({"error": str(e)}, 404)
            return
        except ValueError as e:
            self._json({"error": str(e)}, 400)
            return
        except Exception as e:  # noqa: BLE001
            self._json({"error": f"混音失败：{e}"}, 500)
            return
        self._json(res)

    # -------------------- Phase 4：导演 Agent（SSE） --------------------

    def _sse_start(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Connection", "close")
        self.send_header("X-Accel-Buffering", "no")
        self.end_headers()
        self.close_connection = True
        alive = {"ok": True}

        def emit(event, data):
            if not alive["ok"]:
                return
            try:
                chunk = f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"
                self.wfile.write(chunk.encode("utf-8"))
                self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError, OSError):
                alive["ok"] = False  # 前端断开也继续跑完，结果已落库

        return emit

    def _handle_agent_chat(self):
        data, err = self._read_json_body()
        if err or not isinstance(data, dict):
            self._json({"error": err or "参数格式不对"}, 400)
            return
        pid = str(data.get("project_id") or "").strip()
        text = str(data.get("message") or "").strip()
        if not pid or not text:
            self._json({"error": "project_id 与 message 不能为空"}, 400)
            return
        if not get_store().get_project(pid):
            self._json({"error": "找不到该项目"}, 404)
            return
        if not agent_available():
            self._json({"error": "未配置 AGENT_API_KEY / DEEPSEEK_API_KEY，导演 Agent 不可用"}, 400)
            return
        focus = data.get("focus_shot_index")
        try:
            focus = int(focus) if focus not in (None, "") else None
        except (TypeError, ValueError):
            focus = None
        emit = self._sse_start()
        try:
            res = build_director_agent().run(
                pid, text, focus_shot_index=focus,
                auto_render_single=bool(data.get("auto_render_single")), emit=emit,
            )
            emit("done", {
                "project_updated": res["project_updated"],
                "job_ids": res["job_ids"],
                "compose_ids": res["compose_ids"],
            })
        except Exception as e:  # noqa: BLE001
            emit("error", {"error": str(e)})
            try:
                get_store().add_agent_message(pid, "assistant", f"出错了：{e}", {"error": True})
            except Exception:  # noqa: BLE001
                pass

    def _handle_agent_confirm(self):
        data, err = self._read_json_body()
        if err or not isinstance(data, dict):
            self._json({"error": err or "参数格式不对"}, 400)
            return
        pid = str(data.get("project_id") or "").strip()
        action_id = str(data.get("action_id") or "").strip()
        st = get_store()
        target_msg = None
        for m in st.list_agent_messages(pid, limit=1000):
            act = (m.get("meta") or {}).get("pending_action")
            if isinstance(act, dict) and act.get("id") == action_id:
                target_msg = m
        if target_msg is None:
            self._json({"error": "找不到这张确认卡"}, 404)
            return
        meta = dict(target_msg["meta"])
        if meta.get("confirmed"):
            self._json({"error": "这张确认卡已经执行过了", "job_id": meta.get("confirmed_job_id")}, 409)
            return
        meta["confirmed"] = True
        meta["confirmed_at"] = time.time()
        st.update_agent_message_meta(target_msg["id"], meta)
        try:
            res = build_director_agent().execute_pending_action(pid, meta["pending_action"])
        except Exception as e:  # noqa: BLE001
            meta["confirmed"] = False
            meta["confirm_error"] = str(e)
            st.update_agent_message_meta(target_msg["id"], meta)
            self._json({"error": str(e)}, 400)
            return
        meta["confirmed_job_id"] = res.get("job_id")
        st.update_agent_message_meta(target_msg["id"], meta)
        self._json({"ok": True, "job_id": res.get("job_id"), "shot_uids": res.get("shot_uids") or [],
                    "gpu": res.get("gpu")})

    # -------------------- Phase 3：中文分镜 → 英文提示词编译器 --------------------

    def _handle_compile_shots(self):
        data, err = self._read_json_body()
        if err or not isinstance(data, dict):
            self._json({"error": err or "参数格式不对"}, 400)
            return
        if not compiler_available():
            self._json({"error": "未配置 DEEPSEEK_API_KEY（或 LLM_API_KEY），无法自动编译英文提示词"}, 400)
            return
        pid = str(data.get("project_id") or "").strip()
        proj = get_store().get_project(pid) if pid else None
        shots = data.get("shots")
        if not isinstance(shots, list) or not shots:
            self._json({"error": "shots 不能为空"}, 400)
            return
        prefix = data.get("prefix") if isinstance(data.get("prefix"), str) else (proj or {}).get("prefix", "")
        refs = data.get("ref_images") if isinstance(data.get("ref_images"), list) else (proj or {}).get("ref_images", [])
        dm = str(data.get("dialogue_mode") or (proj or {}).get("dialogue_mode") or "dialogue_en")
        mode = "extract_zh" if data.get("mode") == "extract_zh" else "compile"
        norm = []
        for s in shots:
            if not isinstance(s, dict):
                continue
            norm.append({
                "uid": str(s.get("uid") or ""),
                "scene_zh": s.get("scene_zh") if s.get("scene_zh") is not None else s.get("sceneZh", ""),
                "dialogue": s.get("dialogue") or "",
                "narration": s.get("narration") or "",
                "duration": s.get("duration") or 5,
                "motion": s.get("motion") or "",
                "prompt": s.get("prompt") or "",
                "video_prompt": s.get("video_prompt") if s.get("video_prompt") is not None else s.get("videoPrompt", ""),
            })
        try:
            res = run_compile_shots(prefix, refs, norm, dialogue_mode=dm, mode=mode,
                                    rule_packs=project_rule_packs(proj=proj))
        except ValueError as e:
            self._json({"error": str(e)}, 400)
            return
        except Exception as e:  # noqa: BLE001
            self._json({"error": str(e)}, 400 if "未配置" in str(e) else 502)
            return
        if pid and proj:
            if mode == "compile":
                apply_compiled_to_project(pid, res["shots"])
            else:
                for c in res["shots"]:
                    if c.get("scene_zh"):
                        get_store().patch_project_shot(pid, c["uid"], {"sceneZh": c["scene_zh"]})
        self._json(res)

    # -------------------- Phase 2：算力管理 --------------------

    def _handle_gpu_post(self, action):
        if gpu_mgr is None:
            self._json({"error": "算力管理器未初始化"}, 503)
            return
        data, err = self._read_json_body()
        if err or not isinstance(data, dict):
            self._json({"error": err or "参数格式不对"}, 400)
            return
        try:
            if action == "config":
                gpu_mgr.update_config(data)
                self._json(gpu_status_payload(_cached_caps_for_current()))
            elif action == "switch":
                st = gpu_mgr.switch(data.get("target"), ssh_command=data.get("ssh_command") or None)
                self._json(gpu_status_payload(_cached_caps_for_current()) or st, 202 if st["powerState"] == "booting" else 200)
            elif action == "extend-idle":
                gpu_mgr.extend_idle(data.get("add_seconds") or 900)
                self._json(gpu_status_payload(_cached_caps_for_current()))
            elif action == "shutdown":
                gpu_mgr.shutdown_cloud(reason="manual")
                self._json(gpu_status_payload(_cached_caps_for_current()))
            else:
                self._json({"error": "没有这个地址"}, 404)
        except ValueError as e:
            self._json({"error": str(e)}, 400)
        except Exception as e:  # noqa: BLE001
            self._json({"error": f"算力操作失败：{e}"}, 500)

    def _handle_upload_binary(self, target_dir, allowed_exts, max_bytes, url_prefix):
        length = int(self.headers.get("Content-Length") or 0)
        if length <= 0 or length > max_bytes:
            self._json({"error": f"文件大小不合法（最大 {max_bytes // (1024 * 1024)} MB）"}, 400)
            return
        raw_name = self.headers.get("X-Filename") or "upload"
        try:
            raw_name = os.path.basename(raw_name.strip())
        except Exception:  # noqa: BLE001
            raw_name = "upload"
        ext = os.path.splitext(raw_name)[1].lower()
        if ext not in allowed_exts:
            self._json({"error": f"不支持的文件格式：{ext or '未知'}"}, 400)
            return
        stem = "".join(ch for ch in os.path.splitext(raw_name)[0] if ch.isalnum() or ch in ("-", "_"))[:32] or "file"
        fname = f"{stem}_{uuid.uuid4().hex[:8]}{ext}"
        os.makedirs(target_dir, exist_ok=True)
        body = self.rfile.read(length)
        with open(os.path.join(target_dir, fname), "wb") as f:
            f.write(body)
        self._json({"filename": fname, "url": f"{url_prefix}{fname}", "size": len(body)})

    def _handle_extract_ref_voice(self):
        allowed_exts = (".wav", ".mp3", ".m4a", ".ogg", ".flac", ".mp4", ".mov", ".mkv", ".webm")
        max_bytes = 250 * 1024 * 1024
        length = int(self.headers.get("Content-Length") or 0)
        if length <= 0 or length > max_bytes:
            self._json({"error": "媒体文件大小不合法（最大支持 250 MB 片段）"}, 400)
            return
        qs = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
        raw_name = urllib.parse.unquote(self.headers.get("X-Filename") or "voice.wav")
        try:
            raw_name = os.path.basename(raw_name.strip())
        except Exception:  # noqa: BLE001
            raw_name = "voice.wav"
        ext = os.path.splitext(raw_name)[1].lower()
        if ext not in allowed_exts:
            self._json({"error": f"不支持的音视频格式：{ext or '未知'}"}, 400)
            return

        start_raw = (qs.get("start") or [self.headers.get("X-Start") or "0"])[0]
        dur_raw = (qs.get("duration") or [self.headers.get("X-Duration") or "10"])[0]
        denoise_raw = (qs.get("denoise") or [self.headers.get("X-Denoise") or "1"])[0]
        denoise = str(denoise_raw).strip().lower() not in ("0", "false", "no")

        stem = "".join(
            ch for ch in os.path.splitext(raw_name)[0] if ch.isalnum() or ch in ("-", "_")
        )[:24] or "role"
        out_fname = f"ref_voice_{stem}_{uuid.uuid4().hex[:8]}.wav"
        os.makedirs(AUDIO_DIR, exist_ok=True)
        out_path = os.path.join(AUDIO_DIR, out_fname)

        body = self.rfile.read(length)
        tmp_fd, tmp_src = tempfile.mkstemp(prefix="cs_voice_src_", suffix=ext)
        try:
            with os.fdopen(tmp_fd, "wb") as tf:
                tf.write(body)
            res = extract_clean_voice_sample(
                tmp_src,
                out_path,
                start_sec=start_raw,
                duration_sec=dur_raw,
                denoise=denoise,
            )
            self._json({
                "filename": out_fname,
                "url": f"/audio/{out_fname}",
                "duration": res["duration"],
            })
        except Exception as e:  # noqa: BLE001
            if os.path.exists(out_path):
                try:
                    os.remove(out_path)
                except OSError:
                    pass
            self._json({"error": str(e)}, 400)
        finally:
            if os.path.exists(tmp_src):
                try:
                    os.remove(tmp_src)
                except OSError:
                    pass

    def _handle_narration(self):
        data, err = self._read_json_body()
        if err:
            self._json({"error": err}, 400)
            return
        shots = data.get("shots")
        if not isinstance(shots, list) or not shots:
            self._json({"error": "shots 不能为空"}, 400)
            return
        if len(shots) > 30:
            self._json({"error": "单次最多生成 30 条解说词"}, 400)
            return
        try:
            res = generate_narrations(
                title=data.get("title") or "",
                prefix=data.get("prefix") or "",
                shots=shots,
                style=data.get("style") or "绘本故事",
            )
            self._json(res)
        except Exception as e:  # noqa: BLE001
            code = 400 if "未配置" in str(e) else 502
            self._json({"error": str(e)}, code)

    def _handle_storyboard(self):
        data, err = self._read_json_body()
        if err:
            self._json({"error": err}, 400)
            return
        idea = (data.get("idea") or "").strip()
        if not idea:
            self._json({"error": "请先输入故事创意或主题"}, 400)
            return
        raw_shot_count = data.get("shot_count")
        if raw_shot_count is None:
            shot_count = 6
        elif (
            isinstance(raw_shot_count, bool)
            or not isinstance(raw_shot_count, int)
            or raw_shot_count < 2
            or raw_shot_count > 30
        ):
            self._json({"error": "目标镜头数仅支持 2 ~ 30 的整数"}, 400)
            return
        else:
            shot_count = raw_shot_count

        raw_dur = data.get("target_duration")
        if raw_dur is None or raw_dur == 0:
            target_duration = 0
        elif (
            isinstance(raw_dur, bool)
            or not isinstance(raw_dur, int)
            or raw_dur < 10
            or raw_dur > 300
        ):
            self._json({"error": "目标时长仅支持 10 ~ 300 秒整数"}, 400)
            return
        else:
            target_duration = raw_dur
        raw_mode = (data.get("mode") or "storyboard").strip().lower()
        mode = "video" if raw_mode == "video" else "storyboard"
        raw_dm = (data.get("dialogue_mode") or "narration").strip().lower()
        dialogue_mode = raw_dm if raw_dm in ("narration", "dialogue_en", "dialogue_zh") else "narration"
        ref_images = data.get("ref_images") if isinstance(data.get("ref_images"), list) else []
        try:
            res = generate_storyboard(
                idea=idea,
                shot_count=shot_count,
                target_duration=target_duration,
                visual_style=data.get("visual_style") or "",
                narration_style=data.get("narration_style") or "绘本故事",
                mode=mode,
                ref_images=ref_images,
                dialogue_mode=dialogue_mode,
                rule_packs=project_rule_packs(data.get("project_id") if isinstance(data.get("project_id"), str) else ""),
            )
            self._json(res)
        except Exception as e:  # noqa: BLE001
            code = 400 if "未配置" in str(e) else 502
            self._json({"error": str(e)}, code)

    def _handle_tts(self):
        data, err = self._read_json_body()
        if err:
            self._json({"error": err}, 400)
            return
        items = data.get("items")
        if not isinstance(items, list) or not items:
            self._json({"error": "items 不能为空"}, 400)
            return
        if len(items) > 30:
            self._json({"error": "单次最多合成 30 条配音"}, 400)
            return
        voice = (data.get("voice") or "").strip() or None
        provider = (data.get("provider") or "").strip() or None
        results = []
        try:
            for item in items:
                if not isinstance(item, dict):
                    continue
                uid = str(item.get("uid") or "")
                text = (item.get("text") or "").strip()
                if not text:
                    continue
                res = synthesize_speech(text, TTS_DIR, voice=voice, provider=provider)
                results.append({
                    "uid": uid,
                    "filename": res["filename"],
                    "url": f"/tts/{res['filename']}",
                    "duration": res["duration"],
                    "provider": res["provider"],
                    "voice": res["voice"],
                })
            if not results:
                self._json({"error": "没有需要配音的非空旁白文本"}, 400)
                return
            self._json({"results": results})
        except Exception as e:  # noqa: BLE001
            code = 400 if "未配置" in str(e) else 502
            self._json({"error": str(e)}, code)

    def _handle_bgm_suggest(self):
        data, err = self._read_json_body()
        if err:
            self._json({"error": err}, 400)
            return
        try:
            res = suggest_bgm_tags(
                title=data.get("title") or "",
                prefix=data.get("prefix") or "",
                narrations=data.get("narrations") or [],
            )
            self._json(res)
        except Exception as e:  # noqa: BLE001
            code = 400 if "未配置" in str(e) else 502
            self._json({"error": str(e)}, code)

    def _handle_bgm_generate(self):
        if not os.path.isfile(BGM_WORKFLOW_PATH):
            self._json({"error": "服务端缺少 ACE-Step 1.5 配乐工作流模板"}, 500)
            return
        data, err = self._read_json_body()
        if err:
            self._json({"error": err}, 400)
            return
        tags = (data.get("tags") or "").strip()
        if not tags:
            self._json({"error": "请先输入配乐风格描述 (tags)"}, 400)
            return
        lyrics = (data.get("lyrics") or "").strip() or "[Instrumental]"
        try:
            duration = max(5.0, min(180.0, float(data.get("duration") or 24.0)))
        except (TypeError, ValueError):
            duration = 24.0
        try:
            bpm = max(40, min(220, int(round(float(data.get("bpm") or 96)))))
        except (TypeError, ValueError):
            bpm = 96
        seed = data.get("seed")
        if not isinstance(seed, int) or isinstance(seed, bool):
            seed = abs(hash(f"{tags}_{duration}")) % 2147483647 or 42
        project_id = data.get("project_id") if isinstance(data.get("project_id"), str) else ""
        job = new_bgm_job(
            tags=tags,
            lyrics=lyrics,
            duration=duration,
            seed=seed,
            bpm=bpm,
            project_id=project_id,
        )
        self._json({"job_id": job["id"]}, 202)

    def _handle_save_project(self):
        data, err = self._read_json_body()
        if err:
            self._json({"error": err}, 400)
            return
        if not isinstance(data, dict):
            self._json({"error": "项目数据必须是 JSON 对象"}, 400)
            return
        if "rule_packs" in data:
            if not isinstance(data["rule_packs"], list):
                self._json({"error": "rule_packs 必须是规则包 id 数组"}, 400)
                return
            try:
                data["rule_packs"] = list(normalize_packs(data["rule_packs"]))
            except PromptError as e:
                self._json({"error": str(e)}, 400)
                return
        proj = get_store().upsert_project(data)
        self._json({"project": proj})

    def _handle_generate(self):
        data, err = self._read_json_body()
        if err:
            self._json({"error": err}, 400)
            return
        prompts = [
            p.strip()
            for p in (data.get("prompts") or [])
            if isinstance(p, str) and p.strip()
        ]
        if not prompts:
            self._json({"error": "prompts 为空，至少给一段提示词"}, 400)
            return
        if len(prompts) > 30:
            self._json({"error": "一次最多 30 张"}, 400)
            return
        seed = data.get("seed")
        if not isinstance(seed, int) or isinstance(seed, bool):
            seed = DEFAULT_SEED
        prefix = data.get("prefix") if isinstance(data.get("prefix"), str) else ""
        project_id = data.get("project_id") if isinstance(data.get("project_id"), str) else ""
        raw_uids = data.get("shot_uids") if isinstance(data.get("shot_uids"), list) else []
        engine = data.get("engine") if isinstance(data.get("engine"), str) else "sdxl"
        ref_images = data.get("ref_images") if isinstance(data.get("ref_images"), list) else []
        job = new_job(
            prompts,
            data.get("negative_prompt") or "",
            seed,
            prefix=prefix,
            width=data.get("width"),
            height=data.get("height"),
            project_id=project_id,
            shot_uids=raw_uids,
            engine=engine,
            ref_images=ref_images,
        )
        self._json({"job_id": job["id"]}, 202)

    def _handle_generate_video(self):
        data, err = self._read_json_body()
        if err:
            self._json({"error": err}, 400)
            return
        provider = (data.get("provider") or "local").strip().lower()
        ref_images = data.get("ref_images") if isinstance(data.get("ref_images"), list) else []
        if provider == "bailian":
            if not get_cloud_video_config()["configured"]:
                self._json({"error": "未配置 DASHSCOPE_API_KEY，无法调用百炼云端视频接口"}, 400)
                return
        elif provider in ("local_r2v", "r2v", "ref2v"):
            provider = "local_r2v"
            if not os.path.isfile(REF2V_WORKFLOW_PATH):
                self._json({"error": "服务端缺少 MiniMax H3 Ref2VA 视频工作流模板"}, 500)
                return
            if not ref_images:
                self._json({"error": "H3 参考直出视频请先在 Step 1 上传至少 1 张单人角色参考图"}, 400)
                return
        elif not os.path.isfile(VIDEO_WORKFLOW_PATH):
            self._json({"error": "服务端缺少 MiniMax H3 视频工作流模板"}, 500)
            return
        raw_shots = data.get("shots")
        if not isinstance(raw_shots, list) or not raw_shots:
            self._json({"error": "shots 不能为空，请至少提供 1 个分镜"}, 400)
            return
        if len(raw_shots) > 30:
            self._json({"error": "单次视频队列最多 30 个分镜"}, 400)
            return

        cleaned_shots = []
        for idx, item in enumerate(raw_shots):
            if isinstance(item, str):
                item = {"prompt": item}
            if not isinstance(item, dict):
                self._json({"error": f"第 {idx + 1} 个分镜格式不对"}, 400)
                return
            prompt = (item.get("prompt") or "").strip()
            video_prompt = (item.get("video_prompt") or "").strip()
            dialogue = (item.get("dialogue") or "").strip()
            dialogue_lang = (item.get("dialogue_lang") or "").strip()
            motion = (item.get("motion") or "").strip()
            ff = "" if provider == "local_r2v" else (item.get("first_frame_filename") or "").strip()
            has_zh_draft = bool(item.get("prompt_dirty")) and bool(str(item.get("scene_zh") or "").strip())
            if not prompt and not video_prompt and not dialogue and not ff and not has_zh_draft:
                self._json({"error": f"第 {idx + 1} 个分镜缺少提示词或参考首帧图"}, 400)
                return
            if ff:
                if not _safe_filename(ff):
                    self._json({"error": f"第 {idx + 1} 个参考图文件名不合法"}, 400)
                    return
                if not os.path.isfile(os.path.join(OUT_DIR, ff)):
                    self._json({"error": f"找不到参考首帧图：{ff}"}, 404)
                    return
            cleaned_shots.append({
                "uid": item.get("uid") if isinstance(item.get("uid"), str) else "",
                "prompt": prompt,
                "video_prompt": video_prompt,
                "dialogue": dialogue,
                "dialogue_lang": dialogue_lang,
                "motion": motion,
                "duration": item.get("duration") or 5.0,
                "first_frame_filename": ff,
                "prompt_dirty": bool(item.get("prompt_dirty")),
                "scene_zh": str(item.get("scene_zh") or ""),
                "narration": str(item.get("narration") or ""),
            })

        compiled_shots = []
        if any(s["prompt_dirty"] for s in cleaned_shots):
            dm = str(data.get("dialogue_mode") or "")
            if not dm:
                dm = "dialogue_zh" if any(s.get("dialogue_lang") == "zh" for s in cleaned_shots) else "dialogue_en"
            try:
                cleaned_shots, compiled_shots = compile_dirty_shots(
                    cleaned_shots,
                    data.get("prefix") if isinstance(data.get("prefix"), str) else "",
                    ref_images,
                    dm,
                    project_id=data.get("project_id") if isinstance(data.get("project_id"), str) else "",
                )
            except Exception as e:  # noqa: BLE001
                self._json({"error": f"自动编译英文提示词失败：{e}（可在「高级」面板手动修改英文后重试）"}, 502)
                return

        ref_slots = [{"slot": i + 1, "name": r.get("name")} for i, r in enumerate(ref_images) if isinstance(r, dict)]
        gv_pid = data.get("project_id") if isinstance(data.get("project_id"), str) else ""
        cleaned_shots = [dict(s, **enforce_h3_rules(s, ref_slots, project_rule_packs(gv_pid))) for s in cleaned_shots]

        seed = data.get("seed")
        if not isinstance(seed, int) or isinstance(seed, bool):
            seed = DEFAULT_SEED
        prefix = data.get("prefix") if isinstance(data.get("prefix"), str) else ""
        project_id = data.get("project_id") if isinstance(data.get("project_id"), str) else ""
        raw_uids = data.get("shot_uids") if isinstance(data.get("shot_uids"), list) else []
        default_audio = provider != "bailian"
        raw_mp = data.get("megapixels")
        raw_use_lora = data.get("use_turbo_lora")
        job = new_video_job(
            cleaned_shots,
            seed=seed,
            prefix=prefix,
            width=data.get("width"),
            height=data.get("height"),
            project_id=project_id,
            shot_uids=raw_uids,
            provider=provider,
            cloud_model=data.get("cloud_model") or "wan2.6-i2v-flash",
            resolution=data.get("resolution") or "720P",
            keep_audio=bool(data.get("keep_audio", default_audio)),
            ref_images=ref_images,
            megapixels=raw_mp,
            use_turbo_lora=raw_use_lora if isinstance(raw_use_lora, bool) else None,
        )
        self._json({"job_id": job["id"], "compiled_shots": compiled_shots}, 202)

    def _handle_compose(self):
        if not has_ffmpeg():
            self._json({"error": "服务端未检测到 ffmpeg，无法合成视频"}, 500)
            return
        data, err = self._read_json_body()
        if err:
            self._json({"error": err}, 400)
            return
        try:
            cjob = create_compose_job_from_payload(data)
        except ApiError as e:
            self._json({"error": e.msg}, e.code)
            return
        self._json({"compose_id": cjob["id"]}, 202)

def main(argv=None):
    global COMFYUI, WORKFLOW_PATH, OUT_DIR, COMPOSED_DIR, AUDIO_DIR, TTS_DIR, DB_PATH, store, gpu_mgr  # noqa: PLW0603
    ap = argparse.ArgumentParser(description="Comfy Studio 本地生图工作台")
    ap.add_argument("--host", default="0.0.0.0", help="监听地址（默认 0.0.0.0）")
    ap.add_argument("--port", type=int, default=8899, help="端口（默认 8899）")
    ap.add_argument("--comfyui", default=None, help="本地 ComfyUI 地址（最低优先级回退，优先读 UI 配置 / LOCAL_COMFYUI_URL）")
    ap.add_argument("--workflow", default=None, help="API 格式 workflow 路径")
    ap.add_argument("--out-dir", default=None, help="出图目录")
    ap.add_argument("--db", default=None, help="SQLite 数据库文件路径")
    ap.add_argument("--outputs-dir", default=None, help="全部输出与资产库根目录（默认 ./outputs，测试可隔离）")
    args = ap.parse_args(argv)

    COMFYUI = (os.environ.get("COMFYUI_URL") or "").strip() or args.comfyui or DEFAULT_SERVER
    explicit_local = (os.environ.get("COMFYUI_URL") or "").strip() or (args.comfyui or "")
    WORKFLOW_PATH = args.workflow or os.path.join(BASE_DIR, "workflows", "sdxl_image_api.json")
    outputs_root = args.outputs_dir or os.path.join(BASE_DIR, "outputs")
    _configure_output_paths(outputs_root)
    if args.out_dir:
        OUT_DIR = args.out_dir
    DB_PATH = args.db or os.path.join(outputs_root, "studio.db")
    for d in (OUT_DIR, VIDEO_DIR, COMPOSED_DIR, AUDIO_DIR, TTS_DIR):
        os.makedirs(d, exist_ok=True)

    store = StudioStorage(DB_PATH)
    store.mark_interrupted_on_startup()
    ensure_asset_dirs(ASSETS_DIR)
    try:
        seeded = seed_assets(store, ASSETS_DIR, PRESETS_SFX_DIR, OUT_DIR, AUDIO_DIR)
        if seeded["sfx"] or seeded["actors"]:
            print("剧组资产库种子迁移：音效 %d 条，演员 %d 位" % (len(seeded["sfx"]), len(seeded["actors"])))
    except Exception as e:  # noqa: BLE001
        print("剧组资产库种子迁移失败（不影响启动）：%s" % e)
    prune_staging(STAGING_DIR)

    gpu_mgr = GpuManager(
        settings_getter=lambda k, d=None: get_store().get_setting(k, d),
        settings_setter=lambda k, v: get_store().set_setting(k, v),
        activity_probe=_has_active_gpu_jobs,
        on_endpoint_changed=_invalidate_comfy_caps,
        fallback_local_url=explicit_local,
        tick_sec=float(os.environ.get("GPU_WATCHDOG_TICK_SEC") or 15.0),
    )
    gpu_mgr.start_watchdog()
    gpu_mgr.resume_after_restart()

    threading.Thread(target=worker, daemon=True).start()
    threading.Thread(target=cloud_worker, daemon=True).start()
    threading.Thread(target=compose_worker, daemon=True).start()
    server = ThreadingHTTPServer((args.host, args.port), Handler)
    print("Comfy Studio 工作台运行在 http://%s:%d" % (args.host, args.port))
    print("本机访问：http://127.0.0.1:%d | ComfyUI：%s" % (args.port, current_comfy_url()))
    print("存储数据库：%s" % DB_PATH)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n服务已停止。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
