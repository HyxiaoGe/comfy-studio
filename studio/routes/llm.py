#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""大模型能力：分镜生成、旁白、提示词编译、配乐建议、语音合成。"""
from core.llm_client import generate_narrations, generate_storyboard, suggest_bgm_tags
from core.tts_client import synthesize_speech
from studio import config
from studio.compiler import (
    apply_compiled_to_project,
    compiler_available,
    project_rule_packs,
    run_compile_shots,
)
from studio.state import get_store
from studio.http_base import post


class LlmRoutes:
    @post("/api/llm/compile-shots")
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

    @post("/api/narration")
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

    @post("/api/storyboard")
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

    @post("/api/tts")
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
                res = synthesize_speech(text, config.TTS_DIR, voice=voice, provider=provider)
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

    @post("/api/bgm/suggest")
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
