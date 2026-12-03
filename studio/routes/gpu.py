#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""算力管理：状态查询、切换、延时与关机。"""
from studio import state
from studio.health import gpu_status_payload
from studio.state import cached_caps_for_current
from studio.http_base import get, post


class GpuRoutes:
    @get("/api/gpu/status")
    def _get_gpu_status(self):
        self._json(gpu_status_payload(cached_caps_for_current()) or {"error": "算力管理器未初始化"})

    @post("/api/gpu/", prefix=True)
    def _handle_gpu_post(self, action):
        if state.gpu_mgr is None:
            self._json({"error": "算力管理器未初始化"}, 503)
            return
        data, err = self._read_json_body()
        if err or not isinstance(data, dict):
            self._json({"error": err or "参数格式不对"}, 400)
            return
        try:
            if action == "config":
                state.gpu_mgr.update_config(data)
                self._json(gpu_status_payload(cached_caps_for_current()))
            elif action == "switch":
                st = state.gpu_mgr.switch(data.get("target"), ssh_command=data.get("ssh_command") or None)
                self._json(gpu_status_payload(cached_caps_for_current()) or st, 202 if st["powerState"] == "booting" else 200)
            elif action == "extend-idle":
                state.gpu_mgr.extend_idle(data.get("add_seconds") or 900)
                self._json(gpu_status_payload(cached_caps_for_current()))
            elif action == "shutdown":
                state.gpu_mgr.shutdown_cloud(reason="manual")
                self._json(gpu_status_payload(cached_caps_for_current()))
            else:
                self._json({"error": "没有这个地址"}, 404)
        except ValueError as e:
            self._json({"error": str(e)}, 400)
        except Exception as e:  # noqa: BLE001
            self._json({"error": f"算力操作失败：{e}"}, 500)
