#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""项目、成片记录与成片合成、提示词规则包。"""
from core.ffmpeg_composer import has_ffmpeg
from core.prompt_lib import PromptError, available_packs, normalize_packs
from studio import config
from studio.common import ApiError
from studio.jobs import create_compose_job_from_payload, public_compose_job
from studio.state import compose_jobs, compose_lock, get_store
from studio.http_base import delete, get, post


class ProjectRoutes:
    @get("/api/projects")
    def _get_projects(self):
        self._json({
            "projects": get_store().list_projects(image_dir=config.OUT_DIR, video_dir=config.VIDEO_DIR)
        })

    @get("/api/projects/latest")
    def _get_projects_latest(self):
        self._json({"project": get_store().get_latest_project()})

    @get("/api/projects/", prefix=True)
    def _get_projects_item(self, rest):
        pid = rest
        proj = get_store().get_project(pid)
        if proj is None:
            self._json({"error": "找不到该项目"}, 404)
        else:
            self._json({"project": proj})

    @get("/api/compositions")
    def _get_compositions(self):
        self._json({
            "compositions": get_store().list_compositions(composed_dir=config.COMPOSED_DIR)
        })

    @get("/api/compose/", prefix=True)
    def _get_compose_item(self, rest):
        cid = rest
        with compose_lock:
            cjob = compose_jobs.get(cid)
        if cjob is None:
            cjob = get_store().get_composition(cid)
        if cjob is None:
            self._json({"error": "没有这个合成任务"}, 404)
        else:
            self._json(public_compose_job(cjob))

    @get("/api/prompt-packs")
    def _get_prompt_packs(self):
        self._json({"packs": available_packs()})

    @delete("/api/projects/", prefix=True)
    def _delete_projects_item(self, rest):
        pid = rest
        if not get_store().delete_project(pid):
            self._json({"error": "找不到该项目"}, 404)
            return
        self._json({"ok": True})

    @delete("/api/compositions/", prefix=True)
    def _delete_compositions_item(self, rest):
        cid = rest
        if not get_store().delete_composition(cid, composed_dir=config.COMPOSED_DIR):
            self._json({"error": "找不到该成片记录"}, 404)
            return
        self._json({"ok": True})

    @post("/api/projects")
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

    @post("/api/compose")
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
