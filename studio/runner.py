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


def run_job(job_id):
    st = get_store()
    with jobs_lock:
        job = jobs[job_id]
        job["status"] = "running"
    st.update_job(job_id, status="running")
    # 单个任务全程固定使用开跑时的端点，避免中途热切流导致任务跑一半换服务器。
    # 云端 4090 只装了 H3 视频模型，生图（SDXL/Kontext）和配乐（ACE-Step）固定走本地 3060。
    comfy = current_comfy_url()
    if job.get("mode") != "video" and state.gpu_mgr is not None:
        comfy = state.gpu_mgr.local_url()
    if state.gpu_mgr is not None:
        state.gpu_mgr.touch_activity()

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
        caps = get_comfy_caps(force=is_local_r2v, url=comfy) if not is_cloud else {}
        eff_megapixels = resolve_h3_megapixels(job.get("megapixels"), caps)
        eff_use_turbo_lora = resolve_h3_use_turbo_lora(job.get("use_turbo_lora"))
        if is_local_r2v:
            if not ref_paths:
                raise RuntimeError("本地 H3 参考生视频（Ref2VA）需要至少在 Step 1 上传 1 张角色参考图")
            if not caps.get("h3_ref2v_ready"):
                raise RuntimeError(
                    "ComfyUI 尚未检测到 MiniMax H3 Ref2VA 权重（minimax_h3_ref2va_*.safetensors），"
                    "请下载放入 ComfyUI/models/diffusion_models/ 后刷新，或先使用「首帧图生视频 / 百炼万相」"
                )
            r2v_models = caps.get("h3_ref2v_models") or {}
            set_shot_state(job, 0, "uploading")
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


        def _clip(i):
            return "%s_v%02d" % (job_id, i + 1), int(job.get("seed", DEFAULT_SEED)) + i

        def _first_frame(vshot):
            ff_fname = (vshot.get("first_frame_filename") or "").strip()
            if ff_fname and safe_filename(ff_fname) and os.path.isfile(os.path.join(config.OUT_DIR, ff_fname)):
                return os.path.join(config.OUT_DIR, ff_fname)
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
                        set_shot_state(job, i, "subtitling")
                        render_subtitled_video_preview(
                            latest_item["path"], shot_narr, config.SUB_VIDEO_CACHE_DIR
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
            set_shot_state(job, i, "done")

        if is_cloud:
            for i, vshot in enumerate(video_shots):
                with jobs_lock:
                    job["current_index"] = i + 1
                st.update_job(job_id, current_index=i + 1)
                set_shot_state(job, i, "cloud")
                clip_id, clip_seed = _clip(i)
                ff_local = _first_frame(vshot)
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
                        set_shot_state(job, i, "uploading")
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
                set_shot_state(job, i, "queued")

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
                            set_shot_state(job, idx, snap["stage"], step=snap.get("step"),
                                            steps=snap.get("steps"))

                poller = threading.Thread(target=_poll_progress, daemon=True)
                poller.start()
                try:
                    entry = wait_history(comfy, prompt_id, timeout=max(DEFAULT_TIMEOUT, 1800), poll_interval=3)
                finally:
                    stop_poll.set()
                saved = comfy_download(comfy, entry, config.VIDEO_DIR, clip_id,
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
        saved = comfy_download(comfy, entry, config.OUT_DIR, image_id, ("images",))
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
            if state.gpu_mgr is not None:
                state.gpu_mgr.touch_activity()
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
