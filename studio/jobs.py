#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""任务创建与对外视图：生图 / 生视频 / 配乐 / 成片合成任务的入队与进度展示。"""
import os
import time
import uuid

from core.ffmpeg_composer import (
    DEFAULT_DURATION,
    DEFAULT_FPS,
    DEFAULT_TRANSITION,
    SUPPORTED_MOTIONS,
    SUPPORTED_TRANSITIONS,
    ensure_even,
)
from core.image_runner import DEFAULT_SEED
from core.video_runner import build_video_prompt, plan_h3_shot_dialogue, select_shot_active_refs
from studio import config
from studio.common import ApiError, normalize_size, safe_filename, resolve_ref_audio_path
from studio.compiler import project_rule_packs
from studio.config import DEFAULT_HEIGHT, DEFAULT_WIDTH
from studio.state import (
    cloud_queue,
    compose_jobs,
    compose_lock,
    compose_queue,
    get_store,
    job_queue,
    jobs,
    jobs_lock,
)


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
    "failed": "失败",
}


# 单镜内各阶段对应的进度区间（0~1）
_STAGE_SPAN = {
    "pending": (0.0, 0.0), "uploading": (0.0, 0.02), "queued": (0.0, 0.0), "loading": (0.02, 0.1),
    "encoding": (0.1, 0.14), "processing": (0.1, 0.14), "sampling": (0.14, 0.8), "decoding": (0.8, 0.86),
    "saving": (0.86, 0.9), "finished": (0.9, 0.9), "relaying": (0.9, 0.93), "downloading": (0.93, 0.99), "subtitling": (0.99, 0.995),
    "cloud": (0.05, 0.9), "done": (1.0, 1.0), "failed": (1.0, 1.0),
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
    view = {"stage": stage, "label": label, "pct": round(100.0 * (lo + (hi - lo) * frac), 1)}
    if stage == "failed" and st.get("error"):
        view["error"] = st["error"]
    return view


def set_shot_state(job, idx, stage, **extra):
    with jobs_lock:
        states = job.setdefault("shot_states", [])
        while len(states) <= idx:
            states.append({"stage": "pending"})
        prev = states[idx]
        nxt = {"stage": stage}
        nxt.update({k: v for k, v in extra.items() if v is not None})
        nxt["since"] = prev.get("since") if prev.get("stage") == stage and prev.get("since") else time.time()
        states[idx] = nxt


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
    active = next((v for v in views if v["stage"] not in ("done", "failed", "pending", "queued")), None)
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
        "out_dir": os.path.abspath(config.OUT_DIR),
        "error": job["error"],
        "failed": list(job.get("failed") or []),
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
    w, h = normalize_size(width, height)
    clean_uids = [u if isinstance(u, str) else "" for u in (shot_uids or [])]
    clean_refs = [
        {
            "name": str(r.get("name") or "").strip(),
            "filename": str(r.get("filename") or "").strip(),
        }
        for r in (ref_images or [])
        if isinstance(r, dict) and safe_filename(str(r.get("filename") or "").strip())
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
    w, h = normalize_size(width, height)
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
        if not safe_filename(fn):
            continue
        clean_refs.append(fn)
        char_slot = len(clean_refs)
        ref_labels.append(str(r.get("name") or f"角色{char_slot}").strip() or f"角色{char_slot}")
        if len(clean_refs) <= 5:
            afn = str(r.get("audioFilename") or r.get("audio_filename") or "").strip()
            if safe_filename(afn) and resolve_ref_audio_path(afn):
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
            if not safe_filename(fname):
                raise ApiError(f"第 {idx + 1} 个分镜图片文件名不合法", 400)
            cand_img = os.path.join(config.OUT_DIR, fname)
            if os.path.exists(cand_img):
                img_path = cand_img

        vname = (item.get("video_filename") or "").strip()
        video_path = None
        if vname:
            if not safe_filename(vname):
                raise ApiError(f"第 {idx + 1} 个分镜视频文件名不合法", 400)
            cand_vid = os.path.join(config.VIDEO_DIR, vname)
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
            if not safe_filename(tts_fname.strip()):
                raise ApiError(f"第 {idx + 1} 个配音文件名不合法", 400)
            cand_tts = os.path.join(config.TTS_DIR, tts_fname.strip())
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

    width, height = normalize_size(data.get("width"), data.get("height"))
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
        if not safe_filename(bgm_filename.strip()):
            raise ApiError("BGM 文件名不合法", 400)
        candidate_bgm = os.path.join(config.AUDIO_DIR, bgm_filename.strip())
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
