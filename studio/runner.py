#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""任务执行：后台 worker 线程、ComfyUI 上传下载（含 OSS 中转）、成片合成。"""
import os
import sys
import threading

from core.bgm_runner import build_bgm_workflow
from core.cloud_video_client import generate_cloud_video
from core.comfy_client import (
    delete_queued_prompts,
    download_outputs,
    load_json,
    queue_prompt,
    upload_image,
    wait_history,
)
from core.comfy_progress import ComfyProgressListener
from core.ffmpeg_composer import compose_storyboard_video, probe_media_info, render_subtitled_video_preview
from core.image_runner import (
    DEFAULT_SEED,
    DEFAULT_TIMEOUT,
    build_image_workflow,
    build_kontext_workflow,
    pick_prompt_nodes,
)
from core.oss_relay import oss_relay_available, relay_download_outputs, relay_upload_input
from core.video_runner import build_ref2v_workflow, build_video_workflow
from studio import config, state
from studio.common import safe_filename, resolve_ref_audio_path, resolve_ref_image_path
from studio.config import (
    BGM_WORKFLOW_PATH,
    CLIENT_ID,
    KONTEXT_WORKFLOW_PATH,
    REF2V_WORKFLOW_PATH,
    VIDEO_WORKFLOW_PATH,
)
from studio.jobs import set_shot_state
from studio.state import (
    get_comfy_caps,
    resolve_h3_megapixels,
    resolve_h3_use_turbo_lora,
    cloud_queue,
    compose_jobs,
    compose_lock,
    compose_queue,
    current_comfy_url,
    endpoint_lock,
    get_store,
    job_queue,
    jobs,
    jobs_lock,
)


def _relay_enabled(comfy):
    return state.gpu_mgr is not None and state.gpu_mgr.is_tunnel_url(comfy) and oss_relay_available()


def _note_transfer(job, text):
    if job is not None:
        with jobs_lock:
            job["transfer_note"] = text
    sys.stderr.write(f"[oss-relay] {text}\n")


def comfy_upload(comfy, local_path, job=None):
    """上传参考素材到 ComfyUI；连的是 AutoDL 隧道且配置了 OSS 时走 OSS 中转，失败回退隧道。"""
    if _relay_enabled(comfy):
        try:
            return relay_upload_input(state.gpu_mgr.remote_exec, local_path)
        except Exception as e:  # noqa: BLE001
            _note_transfer(job, f"OSS 上传中转失败，已回退 SSH 隧道：{e}")
    return upload_image(comfy, local_path)


def comfy_download(comfy, entry, out_dir, file_id, media_keys, job=None, idx=None):
    """从 ComfyUI 取回产物；AutoDL 隧道 + OSS 时走 云端→OSS→dev，失败回退隧道（较慢）。"""
    def _prog(d, t):
        if job is not None and idx is not None:
            set_shot_state(job, idx, "downloading", bytes_done=d, bytes_total=t)

    def _stage(stage):
        if job is not None and idx is not None:
            set_shot_state(job, idx, stage)

    if _relay_enabled(comfy):
        try:
            return relay_download_outputs(state.gpu_mgr.remote_exec, entry, out_dir, file_id, media_keys=media_keys,
                                          progress_cb=_prog, stage_cb=_stage)
        except Exception as e:  # noqa: BLE001
            _note_transfer(job, f"OSS 下载中转失败，已回退 SSH 隧道：{e}")
    if job is not None and idx is not None:
        set_shot_state(job, idx, "downloading", bytes_done=0, bytes_total=0)
    return download_outputs(comfy, entry, out_dir, file_id, media_keys=media_keys, overwrite=True,
                            progress_cb=_prog if job is not None and idx is not None else None)


# ---------------------------------------------------------------------------
# 任务执行
#
# - 同一个 ComfyUI 地址（同一张显卡）同一时间只跑一个任务，按提交顺序排队（state.endpoint_lock）；
#   本地 3060 与云端 4090 可以并行，例如云端渲染视频时本地照常生图、配乐。
# - 多镜任务里单镜失败只标记这一镜（job["failed"] + 项目里该镜的错误状态），其余镜头照常完成；
#   全部失败时任务才记为 failed。失败的镜头可以在前端「一键补全缺视频 / 缺图」重跑。
# ---------------------------------------------------------------------------


def _short_error(e):
    msg = str(e) or e.__class__.__name__
    return msg if len(msg) <= 400 else msg[:400] + "…"


def _job_shot_uid(job, i, shot=None):
    uid = (shot or {}).get("uid") or ""
    uids = job.get("shot_uids") or []
    return uid or (uids[i] if i < len(uids) and isinstance(uids[i], str) else "")


def _record_progress(job, st):
    """把内存里的进度（done / results / items / failed）写回数据库。"""
    with jobs_lock:
        snap = {
            "done": job["done"],
            "results": list(job["results"]),
            "items": list(job["items"]),
            "failed": list(job.setdefault("failed", [])),
        }
    st.update_job(job["id"], **snap)


def _fail_shot(job, st, i, err, shot=None, kind="video"):
    """单镜失败：记录到任务与项目，不中断其他镜头。"""
    msg = _short_error(err)
    uid = _job_shot_uid(job, i, shot)
    with jobs_lock:
        job.setdefault("failed", []).append({"index": i, "uid": uid, "error": msg})
        job["done"] += 1
    set_shot_state(job, i, "failed", error=msg)
    _record_progress(job, st)
    sys.stderr.write(f"[job {job['id']}] 第 {i + 1} 镜失败：{msg}\n")
    if job.get("project_id") and uid:
        fields = {"videoStatus": "error", "videoError": msg} if kind == "video" else {"status": "error", "error": msg}
        st.patch_project_shot(job["project_id"], uid, fields)


def _finish_job(job, st):
    with jobs_lock:
        failed = list(job.setdefault("failed", []))
        total = int(job.get("total") or 0)
        if failed and len(failed) >= total:
            job["status"] = "failed"
            job["error"] = failed[0]["error"] if total == 1 else f"全部 {total} 镜失败：{failed[0]['error']}"
        else:
            job["status"] = "done"
            job["error"] = f"{len(failed)}/{total} 镜失败" if failed else ""
        status, error = job["status"], job["error"]
    st.update_job(job["id"], status=status, error=error, failed=failed)


def job_endpoint(job):
    """任务要用的 ComfyUI 地址；百炼云端任务返回 None（不占显卡）。

    云端 4090 只装了 H3 视频模型，生图（SDXL / Kontext）和配乐（ACE-Step）固定走本地 3060。
    """
    if job.get("mode") == "video" and job.get("provider") == "bailian":
        return None
    if job.get("mode") != "video" and state.gpu_mgr is not None:
        return state.gpu_mgr.local_url()
    return current_comfy_url()


def run_job(job_id):
    with jobs_lock:
        job = jobs[job_id]
        job.setdefault("failed", [])
    comfy = job_endpoint(job)
    if comfy is None:
        _run_job_on(job, None)
        return
    # 单个任务全程固定使用开跑时的端点，避免中途热切流导致任务跑一半换服务器
    with endpoint_lock(comfy):
        _run_job_on(job, comfy)


def _run_job_on(job, comfy):
    st = get_store()
    with jobs_lock:
        job["status"] = "running"
    st.update_job(job["id"], status="running")
    if state.gpu_mgr is not None and comfy is not None:
        state.gpu_mgr.touch_activity()
    mode = job.get("mode")
    if mode == "bgm":
        _run_bgm_job(job, st, comfy)
    elif mode == "video" and job.get("provider") == "bailian":
        _run_cloud_video_job(job, st)
    elif mode == "video":
        _run_comfy_video_job(job, st, comfy)
    else:
        _run_image_job(job, st, comfy)


# ---------------------------------------------------------------------------
# 配乐
# ---------------------------------------------------------------------------

def _run_bgm_job(job, st, comfy):
    job_id = job["id"]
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
    saved = comfy_download(comfy, entry, config.AUDIO_DIR, fid, ("audio",))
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
    _record_progress(job, st)
    _finish_job(job, st)


# ---------------------------------------------------------------------------
# 视频：公共部分
# ---------------------------------------------------------------------------

def _video_shots(job):
    return job.get("video_shots") or [
        {"prompt": p, "duration": 5.0, "first_frame_filename": ""} for p in (job.get("prompts") or [])
    ]


def _clip(job, i):
    return "%s_v%02d" % (job["id"], i + 1), int(job.get("seed", DEFAULT_SEED)) + i


def _first_frame(vshot):
    ff_fname = (vshot.get("first_frame_filename") or "").strip()
    if ff_fname and safe_filename(ff_fname) and os.path.isfile(os.path.join(config.OUT_DIR, ff_fname)):
        return os.path.join(config.OUT_DIR, ff_fname)
    return ""


def _ref_paths(job):
    return [resolve_ref_image_path(fn) for fn in (job.get("ref_filenames") or []) if resolve_ref_image_path(fn)]


def _finish_video_shot(job, st, i, vshot, saved, gen_mode, clip_seed):
    """单镜成功：先写项目，最后才记入任务（任何一步抛错都由调用方按单镜失败处理，不会重复计数）。"""
    if not saved:
        raise RuntimeError("ComfyUI 没有返回视频文件")
    prov = job.get("provider") or "local"
    shot_uid = _job_shot_uid(job, i, vshot)
    items = []
    for p in saved:
        info = probe_media_info(p)
        items.append({
            "index": i,
            "uid": shot_uid,
            "filename": os.path.basename(p),
            "url": f"/videos/{os.path.basename(p)}",
            "path": os.path.abspath(p),
            "prompt": vshot.get("prompt") or "",
            "duration": round(info["duration"] or float(vshot.get("duration") or 5.0), 2),
            "has_audio": bool(info["has_audio"]),
            "mode": gen_mode,
            "provider": prov,
            "seed": clip_seed,
            "width": info.get("width") or job["width"],
            "height": info.get("height") or job["height"],
        })
    latest_item = items[-1]
    if job.get("project_id") and shot_uid:
        try:
            proj_snap = st.get_project(job["project_id"])
            shot_narr = ""
            for ps in (proj_snap or {}).get("shots") or []:
                if ps.get("uid") == shot_uid:
                    shot_narr = (ps.get("narration") or "").strip()
                    break
            if shot_narr:
                set_shot_state(job, i, "subtitling")
                render_subtitled_video_preview(latest_item["path"], shot_narr, config.SUB_VIDEO_CACHE_DIR)
        except Exception:  # noqa: BLE001  字幕预览失败不影响出片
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
    with jobs_lock:
        job["results"].extend(it["filename"] for it in items)
        job["items"].extend(items)
        job["done"] += 1
    _record_progress(job, st)
    set_shot_state(job, i, "done")


def _start_video_job(job):
    video_shots = _video_shots(job)
    with jobs_lock:
        job["shot_states"] = [{"stage": "pending"} for _ in video_shots]
    return video_shots


# ---------------------------------------------------------------------------
# 视频：百炼万相（云端 API，逐镜串行）
# ---------------------------------------------------------------------------

def _run_cloud_video_job(job, st):
    video_shots = _start_video_job(job)
    ref_paths = _ref_paths(job)
    for i, vshot in enumerate(video_shots):
        with jobs_lock:
            job["current_index"] = i + 1
        st.update_job(job["id"], current_index=i + 1)
        set_shot_state(job, i, "cloud")
        clip_id, clip_seed = _clip(job, i)
        ff_local = _first_frame(vshot)
        try:
            cres = generate_cloud_video(
                prompt=vshot.get("prompt") or "",
                out_path=os.path.join(config.VIDEO_DIR, f"{clip_id}.mp4"),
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
            _finish_video_shot(job, st, i, vshot, [cres["path"]],
                               cres.get("mode") or ("i2v" if ff_local else "t2v"), clip_seed)
        except Exception as e:  # noqa: BLE001
            _fail_shot(job, st, i, e, vshot)
    _finish_job(job, st)


# ---------------------------------------------------------------------------
# 视频：本地 / 隧道 ComfyUI（MiniMax H3）
# ---------------------------------------------------------------------------

def _prepare_comfy_video(job, comfy):
    """整任务级准备：检查模型、上传参考图与参考音。这里失败说明所有镜头都跑不了，直接让任务失败。"""
    prov = job.get("provider") or "local"
    is_local_r2v = prov == "local_r2v"
    ref_paths = _ref_paths(job)
    caps = get_comfy_caps(force=is_local_r2v, url=comfy)
    ctx = {
        "is_local_r2v": is_local_r2v,
        "megapixels": resolve_h3_megapixels(job.get("megapixels"), caps),
        "use_turbo_lora": resolve_h3_use_turbo_lora(job.get("use_turbo_lora")),
        "uploaded_refs": [],
        "ref_cache": {},
        "audio_cache": {},
        "models": {},
    }
    if is_local_r2v:
        if not ref_paths:
            raise RuntimeError("本地 H3 参考生视频（Ref2VA）需要至少在 Step 1 上传 1 张角色参考图")
        if not caps.get("h3_ref2v_ready"):
            raise RuntimeError(
                "ComfyUI 尚未检测到 MiniMax H3 Ref2VA 权重（minimax_h3_ref2va_*.safetensors），"
                "请下载放入 ComfyUI/models/diffusion_models/ 后刷新，或先使用「首帧图生视频 / 百炼万相」"
            )
        ctx["models"] = caps.get("h3_ref2v_models") or {}
        set_shot_state(job, 0, "uploading")
        for rp in ref_paths[:5]:
            up_name = comfy_upload(comfy, rp, job)
            ctx["uploaded_refs"].append(up_name)
            ctx["ref_cache"][os.path.basename(rp)] = up_name
        for afn in (job.get("ref_audio_filenames") or [])[:5]:
            ap = resolve_ref_audio_path(afn)
            if ap:
                ctx["audio_cache"][afn] = comfy_upload(comfy, ap, job)
        ctx["template"] = load_json(REF2V_WORKFLOW_PATH)
    else:
        ctx["template"] = load_json(VIDEO_WORKFLOW_PATH)
    return ctx


def _build_comfy_video_workflow(job, comfy, ctx, i, vshot):
    clip_id, clip_seed = _clip(job, i)
    if ctx["is_local_r2v"]:
        models = ctx["models"]
        shot_ref_names = [
            ctx["ref_cache"][rfn] for rfn in (vshot.get("ref_image_filenames") or []) if rfn in ctx["ref_cache"]
        ] or ctx["uploaded_refs"]
        shot_aud_names = [
            ctx["audio_cache"][afn] for afn in (vshot.get("ref_audio_filenames") or []) if afn in ctx["audio_cache"]
        ]
        wf = build_ref2v_workflow(
            ctx["template"],
            prompt=vshot.get("prompt") or "",
            ref_image_names=shot_ref_names,
            ref_audio_names=shot_aud_names,
            seed=clip_seed,
            duration=vshot.get("duration") or 5.0,
            width=job["width"],
            height=job["height"],
            filename_prefix=f"video/{clip_id}",
            megapixels=ctx["megapixels"],
            unet_name=models.get("unet"),
            lora_name=models.get("lora"),
            clip_name=models.get("clip"),
            video_vae_name=models.get("video_vae"),
            audio_vae_name=models.get("audio_vae"),
            use_turbo_lora=ctx["use_turbo_lora"],
        )
        return wf, "r2v"
    ff_local = _first_frame(vshot)
    if ff_local:
        set_shot_state(job, i, "uploading")
    first_frame_name = comfy_upload(comfy, ff_local, job) if ff_local else None
    wf = build_video_workflow(
        ctx["template"],
        prompt=vshot.get("prompt") or "",
        seed=clip_seed,
        duration=vshot.get("duration") or 5.0,
        width=job["width"],
        height=job["height"],
        first_frame_name=first_frame_name,
        filename_prefix=f"video/{clip_id}",
        megapixels=ctx["megapixels"],
        use_turbo_lora=ctx["use_turbo_lora"],
    )
    return wf, ("i2v" if first_frame_name else "t2v")


def _run_comfy_video_job(job, st, comfy):
    """一次性把所有镜头提交进 ComfyUI 队列，再按顺序回收结果：
    回传第 i 镜视频（慢速隧道下可能要几分钟）时，显卡已经在渲染第 i+1 镜。"""
    video_shots = _start_video_job(job)
    ctx = _prepare_comfy_video(job, comfy)
    listener = ComfyProgressListener(comfy, CLIENT_ID).start()
    submitted = {}  # index -> (prompt_id, gen_mode)
    try:
        for i, vshot in enumerate(video_shots):
            try:
                wf, gen_mode = _build_comfy_video_workflow(job, comfy, ctx, i, vshot)
                prompt_id = queue_prompt(comfy, wf, CLIENT_ID)
            except Exception as e:  # noqa: BLE001
                _fail_shot(job, st, i, e, vshot)
                continue
            listener.register(prompt_id, wf)
            submitted[i] = (prompt_id, gen_mode)
            set_shot_state(job, i, "queued")

        for i, vshot in enumerate(video_shots):
            if i not in submitted:
                continue
            with jobs_lock:
                job["current_index"] = i + 1
            st.update_job(job["id"], current_index=i + 1)
            prompt_id, gen_mode = submitted[i]
            clip_id, clip_seed = _clip(job, i)
            stop_poll = threading.Event()

            def _poll_progress(pid=prompt_id, idx=i, ev=stop_poll):
                while not ev.wait(1.0):
                    snap = listener.snapshot(pid)
                    if snap and snap.get("stage") not in ("queued", "finished", "error"):
                        set_shot_state(job, idx, snap["stage"], step=snap.get("step"), steps=snap.get("steps"))

            poller = threading.Thread(target=_poll_progress, daemon=True)
            poller.start()
            try:
                entry = wait_history(comfy, prompt_id, timeout=max(DEFAULT_TIMEOUT, 1800), poll_interval=3)
                saved = comfy_download(comfy, entry, config.VIDEO_DIR, clip_id, ("videos", "gifs", "images"),
                                       job=job, idx=i)
                _finish_video_shot(job, st, i, vshot, saved, gen_mode, clip_seed)
            except Exception as e:  # noqa: BLE001
                _fail_shot(job, st, i, e, vshot)
            finally:
                stop_poll.set()
    except BaseException:
        # 任务级异常（非单镜问题）：撤回还在 ComfyUI 队列里的镜头，别让显卡白跑
        delete_queued_prompts(comfy, [pid for pid, _m in submitted.values()])
        raise
    finally:
        listener.stop()
    _finish_job(job, st)


# ---------------------------------------------------------------------------
# 生图（SDXL / FLUX Kontext）
# ---------------------------------------------------------------------------

def _finish_image_shot(job, st, i, prompt, saved):
    """与 _finish_video_shot 相同：先写项目，最后记入任务。"""
    if not saved:
        raise RuntimeError("ComfyUI 没有返回图片文件")
    uid = _job_shot_uid(job, i)
    items = [{
        "index": i,
        "uid": uid,
        "filename": os.path.basename(p),
        "path": os.path.abspath(p),
        "prompt": prompt,
        "seed": job["seed"],
        "width": job["width"],
        "height": job["height"],
    } for p in saved]
    if job.get("project_id") and uid:
        st.patch_project_shot(
            job["project_id"], uid,
            {"filename": items[-1]["filename"], "seed": job["seed"], "status": "ready", "error": ""},
        )
    with jobs_lock:
        job["results"].extend(it["filename"] for it in items)
        job["items"].extend(items)
        job["done"] += 1
    _record_progress(job, st)


def _run_image_job(job, st, comfy):
    use_kontext = (
        job.get("engine") == "kontext"
        and bool(job.get("ref_images"))
        and os.path.isfile(KONTEXT_WORKFLOW_PATH)
    )
    uploaded_ref_names = []
    uploaded_ref_labels = []
    caps_snapshot = get_comfy_caps(force=use_kontext, url=comfy)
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
        template = load_json(config.WORKFLOW_PATH)
        (pos_id, _pos_node), neg = pick_prompt_nodes(template)
        neg_id = neg[0] if neg is not None else None
    preferred_ckpt = (caps_snapshot or {}).get("preferred_sdxl_ckpt") or None
    km = (caps_snapshot or {}).get("kontext_models") or {}

    for i, prompt in enumerate(job["prompts"]):
        with jobs_lock:
            job["current_index"] = i + 1
        st.update_job(job["id"], current_index=i + 1)
        image_id = "%s_%02d" % (job["id"], i + 1)
        try:
            if use_kontext:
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
                wf = build_image_workflow(
                    template,
                    {"id": image_id, "prompt": prompt},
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
            saved = comfy_download(comfy, entry, config.OUT_DIR, image_id, ("images",))
            _finish_image_shot(job, st, i, prompt, saved)
        except Exception as e:  # noqa: BLE001
            _fail_shot(job, st, i, e, kind="image")
    _finish_job(job, st)


def run_compose_job(cid):
    st = get_store()
    with compose_lock:
        cjob = compose_jobs[cid]
        cjob["status"] = "running"
        cjob["stage"] = "准备合成运镜成片…"
    st.update_composition(cid, status="running", stage="准备合成运镜成片…")

    os.makedirs(config.COMPOSED_DIR, exist_ok=True)
    out_name = f"story_{cid}.mp4"
    out_path = os.path.join(config.COMPOSED_DIR, out_name)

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


def _handle_job_crash(job_id, err):
    """任务级失败（不是某一镜的问题，例如模型缺失、参考图上传失败）：任务记为失败，
    尚未完成的镜头在项目里标成错误，前端「补全缺视频 / 缺图」可以直接重跑。"""
    msg = _short_error(err)
    with jobs_lock:
        job = jobs.get(job_id)
        if job is None:
            pending = []
        else:
            job["status"] = "failed"
            job["error"] = msg
            finished = {it.get("index") for it in job.get("items") or []} | {
                f.get("index") for f in job.get("failed") or []}
            uids = [s.get("uid") for s in job.get("video_shots") or []] or list(job.get("shot_uids") or [])
            pending = [(i, u) for i, u in enumerate(uids) if u and i not in finished]
            kind = "video" if job.get("mode") == "video" else "image"
    st = get_store()
    st.update_job(job_id, status="failed", error=msg)
    if job is not None and job.get("project_id") and job.get("mode") != "bgm":
        for i, uid in pending:
            set_shot_state(job, i, "failed", error=msg)
            fields = {"videoStatus": "error", "videoError": msg} if kind == "video" else {"status": "error", "error": msg}
            st.patch_project_shot(job["project_id"], uid, fields)
    sys.stderr.write(f"[job {job_id}] 任务失败：{msg}\n")


# 本地队列的 worker 数：任务之间按显卡互斥（endpoint_lock），所以 worker 数只需多于显卡数，
# 保证排在后面的云端任务不会被前面等本地显卡的任务挡住
JOB_WORKERS = 3


def worker():
    while True:
        job_id = job_queue.get()
        try:
            run_job(job_id)
        except Exception as e:  # noqa: BLE001
            _handle_job_crash(job_id, e)
        finally:
            if state.gpu_mgr is not None:
                state.gpu_mgr.touch_activity()
            job_queue.task_done()


def cloud_worker():
    """百炼云端 API 独立调度线程，不占任何显卡。"""
    while True:
        job_id = cloud_queue.get()
        try:
            run_job(job_id)
        except Exception as e:  # noqa: BLE001
            _handle_job_crash(job_id, e)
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
