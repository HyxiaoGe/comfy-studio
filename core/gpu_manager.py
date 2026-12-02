#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Comfy Studio 双模算力管理器（纯 Python 标准库）：
- 本地 RTX 3060 ⇄ AutoDL 云端 RTX 4090 进程内动态端点热切（get_comfyui_url）
- AutoDL 容器实例 Pro OpenAPI 自动开关机 + 普通实例快捷 SSH 模式
- subprocess 托管本机 SSH 隧道（-L 127.0.0.1:18188 -> 远端 8188）
- 默认 15 分钟闲置自动关机看门狗（daemon 线程，每 15 秒巡检）

所有外部副作用（HTTP / 子进程 / 健康探测）均可注入，便于冒烟测试 mock。
"""

import json
import os
import re
import subprocess
import threading
import time
import urllib.error
import urllib.request

AUTODL_API_BASE = "https://api.autodl.com/api/v1/dev/instance/pro"
DEFAULT_LOCAL_URL = "http://192.168.1.250:8188"
DEFAULT_REMOTE_START_CMD = "/opt/comfy_h3/ensure_comfy.sh"
DEFAULT_IDLE_TIMEOUT = 900
TUNNEL_LOCAL_PORT = 18188
REMOTE_COMFY_PORT = 8188

SETTING_KEYS = (
    "local_comfyui_url",
    "autodl_mode",
    "autodl_api_token",
    "autodl_pro_instance_uuid",
    "autodl_ssh_host",
    "autodl_ssh_port",
    "autodl_ssh_user",
    "autodl_remote_start_cmd",
    "idle_timeout_sec",
    "auto_shutdown_enabled",
    "autodl_hourly_rmb",
    "est_min_per_shot_4090",
    "est_min_per_shot_3060",
    "est_wake_min",
)

SSH_CMD_RE = re.compile(
    r"ssh\s+(?:.*?\s)?-p\s*(?P<port>\d{2,5})\s+(?:.*?\s)?(?:(?P<user>[\w.-]+)@)?(?P<host>[\w.-]+\.[\w.-]+|\d{1,3}(?:\.\d{1,3}){3})",
    flags=re.I,
)
SSH_CMD_RE_ALT = re.compile(
    r"ssh\s+(?:.*?\s)?(?:(?P<user>[\w.-]+)@)?(?P<host>[\w.-]+\.[\w.-]+|\d{1,3}(?:\.\d{1,3}){3})\s+(?:.*?\s)?-p\s*(?P<port>\d{2,5})",
    flags=re.I,
)


def parse_ssh_command(text):
    """解析 `ssh -p 28670 root@connect.nmb1.seetacloud.com` 形式的整行登录指令。"""
    raw = (text or "").strip()
    if not raw:
        return None
    if not raw.lower().startswith("ssh"):
        raw = "ssh " + raw
    m = SSH_CMD_RE.search(raw) or SSH_CMD_RE_ALT.search(raw)
    if not m:
        m2 = re.search(r"(?:(?P<user>[\w.-]+)@)?(?P<host>[\w.-]+\.[\w.-]+):(?P<port>\d{2,5})", raw)
        if not m2:
            return None
        m = m2
    port = int(m.group("port"))
    if not (1 <= port <= 65535):
        return None
    return {"host": m.group("host"), "port": port, "user": m.group("user") or "root"}


def mask_secret(val):
    v = str(val or "")
    if not v:
        return ""
    return "****" + v[-4:] if len(v) > 4 else "****"


# -------------------- 默认副作用实现 --------------------

def _urllib_json(method, url, headers=None, body=None, timeout=20):
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(url, data=data, method=method, headers=dict(headers or {}))
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8") or "{}")
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", "replace")[:300]
        raise RuntimeError(f"AutoDL API HTTP {e.code}：{detail}") from e


def _subprocess_run(cmd, timeout=60):
    r = subprocess.run(cmd, capture_output=True, timeout=timeout)
    return r.returncode, (r.stdout or b"").decode("utf-8", "replace"), (r.stderr or b"").decode("utf-8", "replace")


def _subprocess_popen(cmd):
    return subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)


def _default_health_check(url, timeout=4):
    try:
        with urllib.request.urlopen(url.rstrip("/") + "/system_stats", timeout=timeout) as resp:
            return resp.status == 200
    except Exception:  # noqa: BLE001
        return False


class GpuManager:
    """线程安全的算力管理器。server.py 通过 get_gpu_manager() 获取单例。"""

    def __init__(
        self,
        settings_getter=None,
        settings_setter=None,
        activity_probe=None,
        http=None,
        runner=None,
        popen=None,
        health_check=None,
        on_endpoint_changed=None,
        tick_sec=15.0,
        fallback_local_url=None,
        env=None,
        boot_poll_sec=5.0,
        tunnel_wait_sec=90.0,
        power_on_wait_sec=600.0,
    ):
        self._lock = threading.RLock()
        self._get = settings_getter or (lambda k, d=None: d)
        self._set = settings_setter or (lambda k, v: None)
        self._activity_probe = activity_probe or (lambda: False)
        self._http = http or _urllib_json
        self._run = runner or _subprocess_run
        self._popen = popen or _subprocess_popen
        self._health = health_check or _default_health_check
        self._on_endpoint_changed = on_endpoint_changed
        self.tick_sec = float(tick_sec)
        self._env = env if env is not None else os.environ
        self._fallback_local = (fallback_local_url or "").strip()
        self.boot_poll_sec = float(boot_poll_sec)
        self.tunnel_wait_sec = float(tunnel_wait_sec)
        self.power_on_wait_sec = float(power_on_wait_sec)

        self.active_target = "local"
        self.power_state = "off"  # off | booting | online | stopping
        self.last_active_ts = time.time()
        self.last_event = None
        self._event_seq = 0
        self.tunnel_proc = None
        self.runtime_host = ""
        self.runtime_port = 0
        self.runtime_user = "root"
        self.boot_error = ""
        self._boot_thread = None
        self._boot_done = threading.Event()
        self._boot_done.set()
        self._watchdog_thread = None
        self._stop = threading.Event()

        self._resume_pending = str(self._get("autodl_last_online", "") or "") == "1"

    # -------------------- 配置 --------------------

    def setting(self, key, default=None):
        val = self._get(key, None)
        if val is not None and str(val).strip() != "":
            return str(val).strip()
        env_map = {
            "local_comfyui_url": "LOCAL_COMFYUI_URL",
            "autodl_api_token": "AUTODL_API_TOKEN",
            "autodl_pro_instance_uuid": "AUTODL_PRO_INSTANCE_UUID",
            "idle_timeout_sec": "AUTODL_IDLE_TIMEOUT_SEC",
        }
        env_key = env_map.get(key)
        if env_key and str(self._env.get(env_key) or "").strip():
            return str(self._env.get(env_key)).strip()
        if key == "local_comfyui_url":
            return self._fallback_local or DEFAULT_LOCAL_URL
        return default

    def _float_setting(self, key, default):
        try:
            return float(self.setting(key, default))
        except (TypeError, ValueError):
            return float(default)

    @property
    def auto_shutdown_enabled(self):
        """开发阶段可关闭：看门狗只计时不关机，只有手动「立即关机」才会关。"""
        return str(self.setting("auto_shutdown_enabled", "1")).strip().lower() not in ("0", "false", "no", "off")

    @property
    def idle_timeout_sec(self):
        return max(1.0, self._float_setting("idle_timeout_sec", DEFAULT_IDLE_TIMEOUT))

    def autodl_mode(self):
        mode = self.setting("autodl_mode", "")
        if mode in ("pro_api", "manual_ssh"):
            return mode
        return "pro_api" if self.setting("autodl_api_token") and self.setting("autodl_pro_instance_uuid") else "manual_ssh"

    def autodl_configured(self):
        if self.autodl_mode() == "pro_api":
            return bool(self.setting("autodl_api_token") and self.setting("autodl_pro_instance_uuid"))
        return bool(self.setting("autodl_ssh_host") and self.setting("autodl_ssh_port"))

    def ssh_target(self):
        host = self.runtime_host or self.setting("autodl_ssh_host", "")
        try:
            port = int(self.runtime_port or self.setting("autodl_ssh_port", 0) or 0)
        except (TypeError, ValueError):
            port = 0
        user = self.runtime_user if self.runtime_host else (self.setting("autodl_ssh_user", "root") or "root")
        return host, port, user

    def ssh_command_hint(self):
        host, port, user = self.ssh_target()
        return f"ssh -p {port} {user}@{host}" if host and port else ""

    def config_view(self):
        return {
            "localComfyuiUrl": self.setting("local_comfyui_url"),
            "autodlMode": self.autodl_mode(),
            "autodlApiToken": mask_secret(self.setting("autodl_api_token", "")),
            "autodlApiTokenSet": bool(self.setting("autodl_api_token", "")),
            "autodlProInstanceUuid": self.setting("autodl_pro_instance_uuid", "") or "",
            "autodlSshHost": self.setting("autodl_ssh_host", "") or "",
            "autodlSshPort": self.setting("autodl_ssh_port", "") or "",
            "autodlSshUser": self.setting("autodl_ssh_user", "root") or "root",
            "autodlRemoteStartCmd": self.setting("autodl_remote_start_cmd", DEFAULT_REMOTE_START_CMD),
            "idleTimeoutSec": int(self.idle_timeout_sec),
            "autoShutdownEnabled": self.auto_shutdown_enabled,
            "autodlHourlyRmb": self._float_setting("autodl_hourly_rmb", 2.44),
        }

    def update_config(self, data):
        data = dict(data or {})
        ssh_cmd = str(data.pop("ssh_command", "") or "").strip()
        if ssh_cmd:
            parsed = parse_ssh_command(ssh_cmd)
            if not parsed:
                raise ValueError("无法解析 SSH 登录指令，示例：ssh -p 28670 root@connect.nmb1.seetacloud.com")
            data["autodl_ssh_host"] = parsed["host"]
            data["autodl_ssh_port"] = parsed["port"]
            data["autodl_ssh_user"] = parsed["user"]
            data.setdefault("autodl_mode", "manual_ssh")
        if "autodl_mode" in data and data["autodl_mode"] not in ("pro_api", "manual_ssh"):
            raise ValueError("autodl_mode 只支持 pro_api / manual_ssh")
        if "idle_timeout_sec" in data:
            try:
                val = int(float(data["idle_timeout_sec"]))
            except (TypeError, ValueError) as e:
                raise ValueError("idle_timeout_sec 必须是秒数") from e
            data["idle_timeout_sec"] = max(1, min(24 * 3600, val))
        if "auto_shutdown_enabled" in data:
            data["auto_shutdown_enabled"] = "1" if data["auto_shutdown_enabled"] in (True, 1, "1", "true", "on") else "0"
        if "local_comfyui_url" in data:
            url = str(data["local_comfyui_url"] or "").strip().rstrip("/")
            if url and not re.match(r"^https?://", url):
                raise ValueError("本地 ComfyUI 地址需以 http:// 开头")
            data["local_comfyui_url"] = url
        token = data.get("autodl_api_token")
        if isinstance(token, str) and token.startswith("****"):
            data.pop("autodl_api_token")  # 前端回传脱敏值时不覆盖
        changed = []
        for key in SETTING_KEYS:
            if key in data:
                self._set(key, "" if data[key] is None else str(data[key]).strip())
                changed.append(key)
        if "local_comfyui_url" in changed and self.get_comfyui_url() == self.setting("local_comfyui_url"):
            self._notify_endpoint()
        return self.config_view()

    # -------------------- 端点 --------------------

    def get_comfyui_url(self):
        with self._lock:
            if self.active_target == "autodl" and self.power_state == "online":
                return f"http://127.0.0.1:{TUNNEL_LOCAL_PORT}"
        return (self.setting("local_comfyui_url") or DEFAULT_LOCAL_URL).rstrip("/")

    def _notify_endpoint(self):
        cb = self._on_endpoint_changed
        if cb:
            try:
                cb(self.get_comfyui_url())
            except Exception:  # noqa: BLE001
                pass

    def _log_event(self, level, text):
        with self._lock:
            self._event_seq += 1
            self.last_event = {"id": self._event_seq, "ts": time.time(), "level": level, "text": text}
        return self.last_event

    # -------------------- 活跃度 / 看门狗 --------------------

    def touch_activity(self):
        with self._lock:
            self.last_active_ts = max(self.last_active_ts, time.time())

    def extend_idle(self, add_seconds=900):
        try:
            add = max(1.0, min(6 * 3600.0, float(add_seconds)))
        except (TypeError, ValueError):
            add = 900.0
        with self._lock:
            now = time.time()
            base = max(self.last_active_ts, now - self.idle_timeout_sec)
            self.last_active_ts = min(base + add, now + 6 * 3600.0)
        self._log_event("info", f"已延长云端空闲关机时间 {int(add // 60)} 分钟")
        return self.idle_remaining_sec()

    def idle_remaining_sec(self):
        with self._lock:
            if self.power_state != "online" or not self.auto_shutdown_enabled:
                return None
            return max(0, int(round(self.idle_timeout_sec - (time.time() - self.last_active_ts))))

    def start_watchdog(self):
        if self._watchdog_thread and self._watchdog_thread.is_alive():
            return
        self._stop.clear()
        self._watchdog_thread = threading.Thread(target=self._watchdog_loop, name="gpu-watchdog", daemon=True)
        self._watchdog_thread.start()

    def stop_watchdog(self):
        self._stop.set()

    def _watchdog_loop(self):
        while not self._stop.wait(self.tick_sec):
            try:
                self._watchdog_tick()
            except Exception as e:  # noqa: BLE001
                self._log_event("error", f"看门狗巡检异常：{e}")

    def _watchdog_tick(self):
        busy = False
        try:
            busy = bool(self._activity_probe())
        except Exception:  # noqa: BLE001
            busy = False
        if busy:
            self.touch_activity()
        with self._lock:
            online = self.power_state == "online"
            proc = self.tunnel_proc
            idle_for = time.time() - self.last_active_ts
        if not online:
            return
        if proc is not None and proc.poll() is not None:
            self._log_event("warn", "SSH 隧道意外断开，正在尝试自动重连…")
            host, port, user = self.ssh_target()
            try:
                self._start_tunnel(host, port, user)
            except Exception as e:  # noqa: BLE001
                self._log_event("error", f"隧道重连失败：{e}（云端仍在计费，空闲到点后仍会自动关机）")
        if not busy and idle_for >= self.idle_timeout_sec and self.auto_shutdown_enabled:
            mins = max(1, int(round(self.idle_timeout_sec / 60.0)))
            self.shutdown_cloud(
                reason="idle",
                event_text=f"云端 4090 已闲置满 {mins} 分钟，自动安全关机停费并切回本地 3060",
            )

    # -------------------- AutoDL Pro API --------------------

    def _pro_headers(self):
        return {"Authorization": self.setting("autodl_api_token", ""), "Content-Type": "application/json"}

    @staticmethod
    def _check_api(resp, action):
        if not isinstance(resp, dict):
            raise RuntimeError(f"AutoDL {action} 返回格式异常")
        code = str(resp.get("code") or "").strip().lower()
        if code and code not in ("success", "ok", "0", "200"):
            raise RuntimeError(f"AutoDL {action} 失败：{resp.get('msg') or resp.get('message') or resp}")
        return resp

    def _pro_power_on(self):
        uuid_ = self.setting("autodl_pro_instance_uuid", "")
        resp = self._http("POST", f"{AUTODL_API_BASE}/power_on", self._pro_headers(),
                          {"instance_uuid": uuid_, "payload": "gpu"}, 30)
        return self._check_api(resp, "power_on")

    def _pro_power_off(self):
        uuid_ = self.setting("autodl_pro_instance_uuid", "")
        resp = self._http("POST", f"{AUTODL_API_BASE}/power_off", self._pro_headers(), {"instance_uuid": uuid_}, 30)
        return self._check_api(resp, "power_off")

    @staticmethod
    def _extract_instance(resp, uuid_):
        data = resp.get("data") if isinstance(resp, dict) else None
        items = []
        if isinstance(data, dict):
            for key in ("list", "instances", "items"):
                if isinstance(data.get(key), list):
                    items = data[key]
                    break
            else:
                items = [data]
        elif isinstance(data, list):
            items = data
        for it in items:
            if not isinstance(it, dict):
                continue
            ids = {str(it.get(k) or "") for k in ("uuid", "instance_uuid", "id")}
            if uuid_ in ids or len(items) == 1:
                return it
        return None

    @staticmethod
    def _instance_ssh(inst):
        for key in ("ssh_command", "ssh_cmd", "ssh"):
            if isinstance(inst.get(key), str):
                parsed = parse_ssh_command(inst[key])
                if parsed:
                    return parsed
        host = ""
        for key in ("ssh_domain", "proxy_host", "ssh_host", "host", "domain"):
            if inst.get(key):
                host = str(inst[key]).strip()
                break
        port = 0
        for key in ("ssh_port", "port", "proxy_port"):
            try:
                port = int(inst.get(key) or 0)
            except (TypeError, ValueError):
                port = 0
            if port:
                break
        if host and port:
            return {"host": host, "port": port, "user": str(inst.get("ssh_user") or inst.get("user") or "root")}
        return None

    def _pro_wait_running(self, deadline):
        uuid_ = self.setting("autodl_pro_instance_uuid", "")
        last_status = ""
        while time.time() < deadline:
            resp = self._http("POST", f"{AUTODL_API_BASE}/list", self._pro_headers(),
                              {"page_index": 1, "page_size": 100}, 20)
            self._check_api(resp, "list")
            inst = self._extract_instance(resp, uuid_)
            if inst:
                last_status = str(inst.get("status") or inst.get("state") or "").strip().lower()
                if last_status in ("running", "power_on", "started"):
                    ssh = self._instance_ssh(inst)
                    if ssh:
                        return ssh
            time.sleep(self.boot_poll_sec)
        raise RuntimeError(f"等待 AutoDL 实例开机超时（最后状态：{last_status or '未知'}）")

    # -------------------- SSH / 隧道 --------------------

    @staticmethod
    def _ssh_base(host, port, user, connect_timeout=12):
        return [
            "ssh", "-p", str(port),
            "-o", "StrictHostKeyChecking=accept-new",
            "-o", f"ConnectTimeout={connect_timeout}",
            "-o", "BatchMode=yes",
            f"{user}@{host}",
        ]

    def _remote_start_comfy(self, host, port, user):
        cmd = self.setting("autodl_remote_start_cmd", DEFAULT_REMOTE_START_CMD) or DEFAULT_REMOTE_START_CMD
        code, _out, err = self._run(self._ssh_base(host, port, user) + [cmd], 240)
        if code != 0:
            self._log_event("warn", f"远程拉起 ComfyUI 返回 {code}：{(err or '').strip()[-160:]}（继续尝试建隧道）")

    def _clear_stale_listener(self):
        try:
            code, out, _err = self._run(["lsof", "-ti", f"tcp:{TUNNEL_LOCAL_PORT}"], 5)
        except Exception:  # noqa: BLE001
            return
        if code != 0:
            return
        for pid in [p.strip() for p in (out or "").split() if p.strip().isdigit()]:
            try:
                _c, comm, _e = self._run(["ps", "-p", pid, "-o", "comm="], 5)
            except Exception:  # noqa: BLE001
                continue
            if "ssh" in (comm or "").lower():
                self._run(["kill", pid], 5)

    def _stop_tunnel(self):
        with self._lock:
            proc = self.tunnel_proc
            self.tunnel_proc = None
        if proc is None:
            return
        try:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=5)
                except Exception:  # noqa: BLE001
                    proc.kill()
        except Exception:  # noqa: BLE001
            pass

    def _start_tunnel(self, host, port, user):
        if not host or not port:
            raise RuntimeError("缺少 AutoDL SSH 主机或端口")
        self._stop_tunnel()
        self._clear_stale_listener()
        cmd = [
            "ssh", "-N",
            "-o", "StrictHostKeyChecking=accept-new",
            "-o", "ServerAliveInterval=20",
            "-o", "ServerAliveCountMax=3",
            "-o", "ExitOnForwardFailure=yes",
            "-o", "BatchMode=yes",
            "-L", f"127.0.0.1:{TUNNEL_LOCAL_PORT}:127.0.0.1:{REMOTE_COMFY_PORT}",
            "-p", str(port), f"{user}@{host}",
        ]
        proc = self._popen(cmd)
        with self._lock:
            self.tunnel_proc = proc
        deadline = time.time() + self.tunnel_wait_sec
        url = f"http://127.0.0.1:{TUNNEL_LOCAL_PORT}"
        while time.time() < deadline:
            if proc.poll() is not None:
                err = ""
                try:
                    err = (proc.stderr.read() or b"").decode("utf-8", "replace") if proc.stderr else ""
                except Exception:  # noqa: BLE001
                    err = ""
                raise RuntimeError(f"SSH 隧道进程已退出：{err.strip()[-200:] or '请检查 SSH 公钥免密登录'}")
            if self._health(url):
                return True
            time.sleep(min(2.0, self.boot_poll_sec))
        raise RuntimeError("隧道已建立，但云端 ComfyUI 在限定时间内未响应 /system_stats")

    def local_url(self):
        return (self.setting("local_comfyui_url") or DEFAULT_LOCAL_URL).rstrip("/")

    def is_tunnel_url(self, url):
        return (url or "").rstrip("/") == f"http://127.0.0.1:{TUNNEL_LOCAL_PORT}"

    def remote_exec(self, command, timeout=300):
        """在当前在线的 AutoDL 实例上执行一条 shell 命令，返回 (returncode, stdout, stderr)。"""
        host, port, user = self.ssh_target()
        if not host or not port or self.power_state != "online":
            raise RuntimeError("云端实例不在线，无法执行远程命令")
        return self._run(self._ssh_base(host, port, user, connect_timeout=10) + [command], timeout)

    # -------------------- 唤醒 / 切换 / 关机 --------------------

    def _boot_autodl(self):
        mode = self.autodl_mode()
        powered_by_us = False
        try:
            if mode == "pro_api":
                if not self.autodl_configured():
                    raise RuntimeError("Pro 模式需要先配置 AutoDL API Token 与 pro-xxx 实例 UUID")
                self._log_event("info", "正在调用 AutoDL Pro API 开机…")
                self._pro_power_on()
                powered_by_us = True
                ssh = self._pro_wait_running(time.time() + self.power_on_wait_sec)
                with self._lock:
                    self.runtime_host, self.runtime_port, self.runtime_user = ssh["host"], ssh["port"], ssh["user"]
                host, port, user = ssh["host"], ssh["port"], ssh["user"]
            else:
                host, port, user = self.ssh_target()
                if not host or not port:
                    raise RuntimeError("请先在顶栏粘贴 AutoDL SSH 登录指令（ssh -p <PORT> root@<HOST>）")
            self._log_event("info", "云端已开机，正在远程拉起 ComfyUI 并建立 SSH 隧道…")
            self._remote_start_comfy(host, port, user)
            self._start_tunnel(host, port, user)
            with self._lock:
                self.power_state = "online"
                self.active_target = "autodl"
                self.last_active_ts = time.time()
                self.boot_error = ""
            self._set("autodl_last_online", "1")
            self._set("autodl_runtime_ssh", f"{user}@{host}:{port}")
            self._notify_endpoint()
            self._log_event("success", "云端 4090 已上线，已切流到 AutoDL（1344×768 原生高清）")
            return True
        except Exception as e:  # noqa: BLE001
            self._stop_tunnel()
            with self._lock:
                self.power_state = "off"
                self.active_target = "local"
                self.boot_error = str(e)
            if powered_by_us:
                try:
                    self._pro_power_off()
                except Exception:  # noqa: BLE001
                    pass
            self._set("autodl_last_online", "0")
            self._notify_endpoint()
            self._log_event("error", f"唤醒云端 4090 失败，已切回本地 3060：{e}")
            return False
        finally:
            self._boot_done.set()

    def resume_after_restart(self, async_=True):
        """
        服务重启后重新接管仍在运行的云端实例：只探测 + 重建隧道，绝不开机或关机。
        闲置计时从接管时刻重新开始，避免重启前的闲置时长导致立刻关机。
        """
        if not self._resume_pending:
            return False
        self._resume_pending = False
        saved = str(self._get("autodl_runtime_ssh", "") or "")
        m = re.match(r"^([\w.-]+)@([\w.-]+):(\d+)$", saved)
        if m:
            with self._lock:
                self.runtime_user, self.runtime_host, self.runtime_port = m.group(1), m.group(2), int(m.group(3))
        host, port, user = self.ssh_target()
        if not host or not port:
            self._set("autodl_last_online", "0")
            return False
        with self._lock:
            if self.power_state != "off":
                return False
            self.power_state = "booting"
            self._boot_done.clear()

        def _do():
            try:
                code, _o, _e = self._run(self._ssh_base(host, port, user, connect_timeout=10) + ["echo ok"], 30)
                if code != 0:
                    raise RuntimeError("SSH 连不上（实例可能已关机或已释放）")
                self._remote_start_comfy(host, port, user)
                self._start_tunnel(host, port, user)
                with self._lock:
                    self.power_state = "online"
                    self.active_target = "autodl"
                    self.last_active_ts = time.time()
                self._notify_endpoint()
                self._log_event("success", "服务重启后已重新接管仍在运行的云端 4090（闲置计时已重新开始）")
            except Exception as e:  # noqa: BLE001
                self._stop_tunnel()
                with self._lock:
                    self.power_state = "off"
                    self.active_target = "local"
                    self.runtime_host, self.runtime_port = "", 0
                self._set("autodl_last_online", "0")
                self._notify_endpoint()
                self._log_event("warn", f"上次在线的云端 4090 未能重新接管：{e}。如实例仍在运行请到 AutoDL 控制台确认")
            finally:
                self._boot_done.set()

        if async_:
            threading.Thread(target=_do, name="autodl-resume", daemon=True).start()
        else:
            _do()
        return True

    def _start_boot_async(self):
        with self._lock:
            if self.power_state == "booting":
                return False
            if self.power_state == "online":
                return False
            self.power_state = "booting"
            self.boot_error = ""
            self._boot_done.clear()
            self._boot_thread = threading.Thread(target=self._boot_autodl, name="autodl-boot", daemon=True)
            self._boot_thread.start()
        return True

    def switch(self, target, ssh_command=None, async_=True):
        tgt = str(target or "").strip().lower()
        if tgt not in ("local", "autodl"):
            raise ValueError("target 只支持 local / autodl")
        if ssh_command:
            self.update_config({"ssh_command": ssh_command})
        if tgt == "local":
            with self._lock:
                self.active_target = "local"
            self._notify_endpoint()
            if self.power_state == "online":
                self._log_event("info", "已切回本地 3060（云端仍在线，空闲到点后自动关机，可点「立即关机」）")
            return self.status()
        with self._lock:
            state = self.power_state
        if state == "online":
            with self._lock:
                self.active_target = "autodl"
                self.last_active_ts = time.time()
            self._notify_endpoint()
            return self.status()
        if not self.autodl_configured():
            raise ValueError(
                "尚未配置 AutoDL：请粘贴 SSH 登录指令，或填写 Pro API Token 与实例 UUID"
            )
        self._start_boot_async()
        if not async_:
            self._boot_done.wait(self.power_on_wait_sec + self.tunnel_wait_sec + 300)
        return self.status()

    def ensure_autodl_online(self, timeout=900):
        with self._lock:
            if self.power_state == "online":
                self.active_target = "autodl"
                self.last_active_ts = time.time()
                return True
        if not self.autodl_configured():
            return False
        self._start_boot_async()
        self._boot_done.wait(timeout)
        with self._lock:
            return self.power_state == "online"

    def shutdown_cloud(self, reason="manual", event_text=None):
        with self._lock:
            prev = self.power_state
            if prev == "off" and self.tunnel_proc is None:
                self.active_target = "local"
                return self.status()
            self.active_target = "local"
            self.power_state = "stopping"
        self._notify_endpoint()
        mode = self.autodl_mode()
        errors = []
        if mode == "pro_api":
            self._stop_tunnel()
            try:
                self._pro_power_off()
            except Exception as e:  # noqa: BLE001
                errors.append(str(e))
        else:
            host, port, user = self.ssh_target()
            if host and port:
                try:
                    code, _o, err = self._run(
                        self._ssh_base(host, port, user, connect_timeout=6)
                        + ["nohup shutdown -h now >/dev/null 2>&1 &"],
                        30,
                    )
                    if code not in (0, 255):
                        errors.append(err.strip()[-160:])
                except Exception as e:  # noqa: BLE001
                    errors.append(str(e))
            self._stop_tunnel()
        with self._lock:
            self.power_state = "off"
            self.runtime_host = ""
            self.runtime_port = 0
        self._set("autodl_last_online", "0")
        if errors:
            self._log_event("error", f"已切回本地 3060，但云端关机指令可能未生效，请到 AutoDL 控制台确认：{errors[0]}")
        else:
            text = event_text or (
                "已立即关停云端 4090 并切回本地 3060" if reason == "manual" else "云端 4090 已关机，已切回本地 3060"
            )
            self._log_event("success" if reason == "manual" else "warn", text)
        return self.status()

    # -------------------- 状态 --------------------

    def status(self, caps=None):
        caps = caps or {}
        with self._lock:
            state = self.power_state
            target = self.active_target
            boot_err = self.boot_error
            evt = dict(self.last_event) if self.last_event else None
        return {
            "activeTarget": target,
            "powerState": state,
            "comfyuiUrl": self.get_comfyui_url(),
            "localComfyuiUrl": self.setting("local_comfyui_url"),
            "gpuName": caps.get("gpu_name", ""),
            "vramGb": caps.get("vram_gb", 0.0),
            "h3Megapixels": caps.get("h3_megapixels"),
            "idleTimeoutSec": int(self.idle_timeout_sec),
            "idleRemainingSec": self.idle_remaining_sec(),
            "autoShutdownEnabled": self.auto_shutdown_enabled,
            "autodlMode": self.autodl_mode(),
            "autodlConfigured": self.autodl_configured(),
            "sshCommandHint": self.ssh_command_hint(),
            "bootError": boot_err,
            "lastEvent": evt,
            "config": self.config_view(),
        }

    def estimate(self, shot_count, target, need_wake):
        """返回 (预估分钟, 预估费用 ¥)。默认常数由「6 镜 + 唤醒 = 16 分钟 ≈ ¥0.65」反推。"""
        n = max(0, int(shot_count or 0))
        if target == "autodl":
            per = self._float_setting("est_min_per_shot_4090", 2.5)
            wake = self._float_setting("est_wake_min", 1.0) if need_wake else 0.0
            minutes = n * per + wake
            rmb = minutes / 60.0 * self._float_setting("autodl_hourly_rmb", 2.44)
            return int(round(minutes)), round(rmb, 2)
        per = self._float_setting("est_min_per_shot_3060", 6.0)
        return int(round(n * per)), 0.0


_singleton = None
_singleton_lock = threading.Lock()


def get_gpu_manager(**kwargs):
    global _singleton  # noqa: PLW0603
    with _singleton_lock:
        if _singleton is None or kwargs:
            _singleton = GpuManager(**kwargs)
        return _singleton


__all__ = ["GpuManager", "get_gpu_manager", "parse_ssh_command", "mask_secret"]
