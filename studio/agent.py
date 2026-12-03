#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""导演 Agent 的服务端上下文（把 Agent 工具调用落到存储、任务队列与算力管理器）。"""
import copy
import threading
import time

from core.director_agent import DirectorAgent, default_tool_llm, get_agent_llm_config
from core.ffmpeg_composer import SUPPORTED_TRANSITIONS, has_ffmpeg
from core.image_runner import DEFAULT_SEED
from core.llm_client import generate_storyboard
from core.prompt_rules import enforce_h3_rules
from core.storage import diff_project
from studio import state
from studio.assets import mix_shot_sfx, public_actor, public_sfx
from studio.common import ApiError
from studio.compiler import (
    load_fake_llm,
    compile_dirty_shots,
    compiler_available,
    project_rule_packs,
    run_compile_shots,
)
from studio.health import gpu_status_payload
from studio.jobs import create_compose_job_from_payload, new_video_job
from studio.state import cached_caps_for_current, get_comfy_caps, get_store, job_queue, jobs, jobs_lock


class AgentContext:
    """导演 Agent 的服务端依赖注入：所有副作用都复用现有管线函数。"""

    def __init__(self):
        # 每个工具读到的项目快照。保存时只写「相对快照改了什么」：Agent 等大模型编译的这几秒里，
        # 后台任务可能刚回写了某镜的视频，整份覆盖会把它冲掉。
        self._loaded = {}

    def get_project(self, pid):
        proj = get_store().get_project(pid)
        if proj is not None:
            self._loaded[pid] = copy.deepcopy(proj)
        return proj

    def save_project(self, proj):
        pid = proj.get("id")
        base = self._loaded.get(pid)
        if base is None:
            return get_store().upsert_project(proj)
        changes = diff_project(base, proj)
        saved = get_store().apply_project_changes(pid, changes) if changes else get_store().get_project(pid)
        if saved is not None:
            self._loaded[pid] = copy.deepcopy(saved)
        return saved

    def list_actors(self):
        return [public_actor(a) for a in get_store().list_actors()]

    def list_sfx(self):
        return [public_sfx(x) for x in get_store().list_sfx()]

    def mix_sfx(self, pid, shot_index0, sfx_id, mode, timestamps_ms, volume):
        return mix_shot_sfx(pid, sfx_id, shot_index=shot_index0, mode=mode,
                            timestamps_ms=timestamps_ms, volume=volume)

    def gpu_status(self):
        return gpu_status_payload(cached_caps_for_current()) or {"activeTarget": "local", "powerState": "off"}

    def gpu_control(self, action):
        if state.gpu_mgr is None:
            raise RuntimeError("算力管理器未初始化")
        if action == "switch_local":
            return state.gpu_mgr.switch("local")
        if action == "switch_autodl":
            return state.gpu_mgr.switch("autodl")
        if action == "shutdown":
            return state.gpu_mgr.shutdown_cloud(reason="manual")
        return self.gpu_status()

    def gpu_estimate(self, n, target, need_wake):
        if state.gpu_mgr is None:
            return (n * 6, 0.0)
        return state.gpu_mgr.estimate(n, target, need_wake)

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
        if state.gpu_mgr is not None and not need_wake:
            st = state.gpu_mgr.status()
            if target == "local" and st["activeTarget"] != "local":
                state.gpu_mgr.switch("local")
            elif target == "autodl" and st["powerState"] == "online" and st["activeTarget"] != "autodl":
                state.gpu_mgr.switch("autodl")
        if refs:
            if need_wake:
                provider = "local_r2v"
            else:
                caps = get_comfy_caps()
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
                ok = state.gpu_mgr.ensure_autodl_online() if state.gpu_mgr is not None else False
                if ok:
                    job_queue.put(job_id)
                    return
                err = "唤醒云端 4090 失败：" + ((state.gpu_mgr.boot_error if state.gpu_mgr else "") or "未配置 AutoDL")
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
    fake = load_fake_llm()
    llm = getattr(fake, "agent_llm", None) if fake else None
    return DirectorAgent(AgentContext(), llm_call=llm or default_tool_llm)


def agent_available():
    fake = load_fake_llm()
    return bool(get_agent_llm_config()["api_key"]) or bool(fake and getattr(fake, "agent_llm", None))
