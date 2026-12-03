#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""健康检查、任务状态、生图 / 生视频 / 配乐任务提交。"""
import os
from core.cloud_video_client import get_cloud_video_config
from core.image_runner import DEFAULT_SEED
from core.prompt_rules import enforce_h3_rules
from studio import config
from studio.common import safe_filename
from studio.compiler import compile_dirty_shots, project_rule_packs
from studio.config import BGM_WORKFLOW_PATH, REF2V_WORKFLOW_PATH, VIDEO_WORKFLOW_PATH
from studio.health import health
from studio.jobs import new_bgm_job, new_job, new_video_job, public_job
from studio.state import get_store, jobs, jobs_lock
from studio.http_base import get, post


class JobRoutes:
    @get("/api/health")
    def _get_health(self):
        self._json(health())

    @get("/api/jobs")
    def _get_jobs(self):
        self._json({"jobs": [public_job(j) for j in get_store().list_jobs()]})

    @get("/api/status/", prefix=True)
    def _get_status_item(self, rest):
        job_id = rest
        with jobs_lock:
            job = jobs.get(job_id)
        if job is None:
            job = get_store().get_job(job_id)
        if job is None:
            self._json({"error": "没有这个任务"}, 404)
        else:
            self._json(public_job(job))

    @post("/api/bgm/generate")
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

    @post("/api/generate")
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

    @post("/api/generate-video")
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
                if not safe_filename(ff):
                    self._json({"error": f"第 {idx + 1} 个参考图文件名不合法"}, 400)
                    return
                if not os.path.isfile(os.path.join(config.OUT_DIR, ff)):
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
