#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""剧组资产库：演员 / 音效的对外视图、AI 定妆照与音色候选、单镜混音。"""
import json
import os
import re
import shutil
import time

from core.asset_library import compute_rms_windows, mix_sfx_into_video, plan_sfx_timestamps, raw_backup_path
from core.bailian_media import STYLE_PRESETS
from core.ffmpeg_composer import probe_media_info, render_subtitled_video_preview
from studio import config
from studio.common import (
    safe_filename,
    studio_asset_url,
    resolve_ref_audio_path,
    resolve_ref_image_path,
)
from studio.config import ACTOR_TEMPLATES_PATH
from studio.state import get_store


def _signature_sfx_view(sid):
    item = get_store().get_sfx(sid) if sid else None
    if not item or not os.path.isfile(os.path.join(config.SFX_DIR, item.get("filename") or "")):
        return {"signatureSfxId": sid if item else "", "signatureSfxName": "", "signatureSfxUrl": ""}
    return {"signatureSfxId": sid, "signatureSfxName": item["name"],
            "signatureSfxUrl": studio_asset_url("sfx", item["filename"])}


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
        "imageUrl": studio_asset_url("actors", img) if img and resolve_ref_image_path(img) else "",
        "audioFilename": aud,
        "audioUrl": studio_asset_url("actors", aud) if aud and resolve_ref_audio_path(aud) else "",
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


def staging_meta(fn):
    side = os.path.join(config.STAGING_DIR, str(fn) + ".json")
    if safe_filename(str(fn)) and os.path.isfile(side):
        try:
            with open(side, "r", encoding="utf-8") as f:
                data = json.load(f)
                return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}
    return {}


def write_staging_meta(fn, meta):
    with open(os.path.join(config.STAGING_DIR, fn + ".json"), "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False)


def portrait_source(filename):
    """读取候选图的来源记录（模型 / 画风 / 方式）；旧文件没有记录时按文件名与历史默认值推断。"""
    fn = str(filename or "")
    meta = staging_meta(fn)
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
    if not os.path.isdir(config.STAGING_DIR):
        return []
    items = []
    for fn in os.listdir(config.STAGING_DIR):
        if fn.startswith(("portrait_", "stylecmp_")) and fn.lower().endswith((".png", ".jpg", ".jpeg", ".webp")):
            fp = os.path.join(config.STAGING_DIR, fn)
            try:
                items.append((os.path.getmtime(fp), fn))
            except OSError:
                pass
    items.sort(reverse=True)
    used = {a.get("image_filename") for a in get_store().list_actors()}
    out = []
    for mt, fn in items:
        src = portrait_source(fn)
        if not show_all and not _candidate_belongs(staging_meta(fn), template_id, actor_id):
            continue
        out.append({"filename": fn, "url": studio_asset_url("staging", fn), "createdAt": mt, "used": fn in used,
                    "source": src["label"], "templateId": src["template_id"]})
        if len(out) >= limit:
            break
    return out


def list_voice_candidates(limit=30, template_id="", show_all=False, actor_id=""):
    """列出 staging 里 7 天内 AI 设计过的音色（试音音频 + 声音描述），按角色模板过滤。"""
    if not os.path.isdir(config.STAGING_DIR):
        return []
    items = []
    for fn in os.listdir(config.STAGING_DIR):
        if fn.startswith("voice_vd_") and fn.lower().endswith(".wav"):
            try:
                items.append((os.path.getmtime(os.path.join(config.STAGING_DIR, fn)), fn))
            except OSError:
                pass
    items.sort(reverse=True)
    used = {a.get("audio_filename") for a in get_store().list_actors()}
    out = []
    for mt, fn in items:
        meta = staging_meta(fn)
        if not show_all and not _candidate_belongs(meta, template_id, actor_id):
            continue
        out.append({
            "filename": fn, "url": studio_asset_url("staging", fn), "createdAt": mt, "used": fn in used,
            "duration": round(float(probe_media_info(os.path.join(config.STAGING_DIR, fn)).get("duration") or 0.0), 2),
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
        "url": studio_asset_url("sfx", fn) if fn else "",
        "duration": item.get("duration") or 0.0,
        "defaultVolume": item.get("default_volume") or 1.35,
        "exists": bool(fn and os.path.isfile(os.path.join(config.SFX_DIR, fn))),
        "createdAt": item.get("created_at"),
    }


def adopt_into_actor_dir(filename, legacy_dir):
    """把旧目录（outputs/images 或 outputs/audio）里已存在的素材复制进受保护演员库目录。"""
    fn = str(filename or "").strip()
    if not fn or not safe_filename(fn):
        return ""
    dst = os.path.join(config.ACTOR_DIR, fn)
    if os.path.isfile(dst):
        return fn
    src = os.path.join(legacy_dir, fn)
    if os.path.isfile(src):
        os.makedirs(config.ACTOR_DIR, exist_ok=True)
        shutil.copy2(src, dst)
        return fn
    stg = os.path.join(config.STAGING_DIR, fn)
    if os.path.isfile(stg):
        os.makedirs(config.ACTOR_DIR, exist_ok=True)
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
    if not vfn or not safe_filename(vfn):
        raise ValueError(f"第 {idx + 1} 镜还没有生成视频，无法混音")
    vpath = os.path.join(config.VIDEO_DIR, vfn)
    if not os.path.isfile(vpath):
        raise FileNotFoundError(f"找不到第 {idx + 1} 镜视频文件：{vfn}")
    sfx = st.get_sfx(sfx_id)
    if sfx is None:
        raise LookupError(f"音效库中没有该音效：{sfx_id}")
    spath = os.path.join(config.SFX_DIR, sfx["filename"])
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
            render_subtitled_video_preview(vpath, narr, config.SUB_VIDEO_CACHE_DIR)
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
