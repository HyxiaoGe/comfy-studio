#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""导演 Agent：对话（SSE）、确认卡、历史消息。"""
import json
import time
import urllib.parse
from studio.agent import agent_available, build_director_agent
from studio.state import get_store
from studio.http_base import delete, get, post


class AgentRoutes:
    @get("/api/agent/messages")
    def _get_agent_messages(self):
        qs = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
        pid = (qs.get("project_id") or [""])[0].strip()
        self._json({"messages": get_store().list_agent_messages(pid) if pid else [],
                    "available": agent_available()})

    @delete("/api/agent/messages")
    def _delete_agent_messages(self):
        qs = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
        pid = (qs.get("project_id") or [""])[0].strip()
        if not pid:
            self._json({"error": "缺少 project_id"}, 400)
            return
        self._json({"ok": True, "deleted": get_store().clear_agent_messages(pid)})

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

    @post("/api/agent/chat")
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

    @post("/api/agent/confirm-action")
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
