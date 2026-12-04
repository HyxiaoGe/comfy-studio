#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
ComfyUI 实时进度监听（纯标准库手写最小 WebSocket 客户端）：
订阅 ws://<comfy>/ws?clientId=<id>，解析 executing / progress / execution_cached 事件，
按 prompt_id 维护「当前节点 + 采样步数」，供任务进度展示使用。

只读、尽力而为：连接失败或中途断开都不影响任务本身（任务仍以 /history 轮询结果为准）。
"""

import base64
import json
import os
import socket
import struct
import threading
import time
import urllib.parse

LOADER_HINTS = ("loader", "load")
SAMPLER_HINTS = ("sampler", "ksampler", "samplercustom")
DECODE_HINTS = ("decode",)
SAVE_HINTS = ("save", "preview", "output")
ENCODE_HINTS = ("encode", "textencode", "cliptext", "reference", "audio")

# 二进制帧（潜空间预览图）累计超过该字节数就主动断开，避免挤占慢速隧道带宽
MAX_BINARY_BYTES = 2 * 1024 * 1024


def classify_node(class_type):
    c = (class_type or "").lower()
    if any(h in c for h in SAMPLER_HINTS):
        return "sampling"
    if any(h in c for h in DECODE_HINTS):
        return "decoding"
    if any(h in c for h in SAVE_HINTS):
        return "saving"
    if any(h in c for h in LOADER_HINTS):
        return "loading"
    if any(h in c for h in ENCODE_HINTS):
        return "encoding"
    return "processing"


class _WsClient:
    """只实现客户端读取所需的最小子集：握手、读帧（含分片）、回 pong、关闭。"""

    def __init__(self, url, timeout=10):
        u = urllib.parse.urlsplit(url)
        if u.scheme not in ("ws", "http"):
            raise ValueError("仅支持 ws:// 明文连接")
        self.host = u.hostname
        self.port = u.port or 80
        self.path = (u.path or "/") + (f"?{u.query}" if u.query else "")
        self.sock = socket.create_connection((self.host, self.port), timeout=timeout)
        key = base64.b64encode(os.urandom(16)).decode()
        req = (
            f"GET {self.path} HTTP/1.1\r\nHost: {self.host}:{self.port}\r\n"
            "Upgrade: websocket\r\nConnection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n"
        )
        self.sock.sendall(req.encode())
        head = b""
        while b"\r\n\r\n" not in head:
            chunk = self.sock.recv(1024)
            if not chunk:
                raise ConnectionError("WebSocket 握手被关闭")
            head += chunk
            if len(head) > 16384:
                raise ConnectionError("WebSocket 握手响应过长")
        status_line, _, rest = head.partition(b"\r\n")
        if b" 101 " not in status_line + b" ":
            raise ConnectionError(f"WebSocket 握手失败：{status_line.decode('latin-1')}")
        self._buf = rest.partition(b"\r\n\r\n")[2]

    def _read_exact(self, n):
        while len(self._buf) < n:
            chunk = self.sock.recv(max(4096, n - len(self._buf)))
            if not chunk:
                raise ConnectionError("WebSocket 连接已关闭")
            self._buf += chunk
        out, self._buf = self._buf[:n], self._buf[n:]
        return out

    def _send(self, opcode, payload=b""):
        mask = os.urandom(4)
        n = len(payload)
        hdr = bytes([0x80 | opcode])
        if n < 126:
            hdr += bytes([0x80 | n])
        elif n < 65536:
            hdr += bytes([0x80 | 126]) + struct.pack("!H", n)
        else:
            hdr += bytes([0x80 | 127]) + struct.pack("!Q", n)
        masked = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
        self.sock.sendall(hdr + mask + masked)

    def recv_message(self):
        """返回 (opcode, payload)；opcode 1=文本、2=二进制、8=关闭。自动处理 ping 与分片。"""
        frags = []
        first_op = None
        while True:
            b1, b2 = self._read_exact(2)
            fin = bool(b1 & 0x80)
            op = b1 & 0x0F
            n = b2 & 0x7F
            if n == 126:
                n = struct.unpack("!H", self._read_exact(2))[0]
            elif n == 127:
                n = struct.unpack("!Q", self._read_exact(8))[0]
            mask = self._read_exact(4) if b2 & 0x80 else None
            payload = self._read_exact(n) if n else b""
            if mask:
                payload = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
            if op == 9:
                self._send(10, payload)
                continue
            if op == 10:
                continue
            if op == 8:
                return 8, payload
            if op in (1, 2):
                first_op = op
            frags.append(payload)
            if fin:
                return first_op or op, b"".join(frags)

    def close(self):
        try:
            self._send(8, struct.pack("!H", 1000))
        except Exception:  # noqa: BLE001
            pass
        try:
            self.sock.close()
        except Exception:  # noqa: BLE001
            pass


class ComfyProgressListener:
    """
    后台线程订阅 ComfyUI 进度。用法：
        lst = ComfyProgressListener(server, client_id); lst.start()
        lst.register(prompt_id, workflow)         # 提交 prompt 后登记节点类型映射
        lst.snapshot(prompt_id) -> {"stage", "node_class", "step", "steps", "ts"} | None
        lst.stop()
    """

    def __init__(self, server, client_id, reconnect=True):
        base = (server or "").rstrip("/")
        scheme = "ws" if base.startswith("http://") else "wss" if base.startswith("https://") else "ws"
        host = base.split("://", 1)[-1]
        self.url = f"{scheme}://{host}/ws?clientId={urllib.parse.quote(client_id)}"
        self.reconnect = reconnect
        self._lock = threading.Lock()
        self._nodes = {}   # prompt_id -> {node_id: class_type}
        self._state = {}   # prompt_id -> dict
        self._stop = threading.Event()
        self._thread = None
        self._ws = None
        self.connected = False
        self.last_error = ""
        self.binary_bytes = 0

    def start(self):
        if self.url.startswith("wss://"):
            self.last_error = "暂不支持 wss 进度订阅"
            return self
        self._thread = threading.Thread(target=self._loop, name="comfy-progress", daemon=True)
        self._thread.start()
        return self

    def stop(self):
        self._stop.set()
        ws = self._ws
        if ws is not None:
            ws.close()

    def register(self, prompt_id, workflow):
        mapping = {}
        if isinstance(workflow, dict):
            for nid, node in workflow.items():
                if isinstance(node, dict):
                    mapping[str(nid)] = str(node.get("class_type") or "")
        with self._lock:
            self._nodes[prompt_id] = mapping
            self._state.setdefault(prompt_id, {"stage": "queued", "node_class": "", "step": 0, "steps": 0,
                                               "ts": time.time()})

    def snapshot(self, prompt_id):
        with self._lock:
            st = self._state.get(prompt_id)
            return dict(st) if st else None

    def _set(self, prompt_id, **kw):
        if not prompt_id:
            return
        with self._lock:
            st = self._state.setdefault(prompt_id, {"stage": "queued", "node_class": "", "step": 0, "steps": 0})
            st.update(kw)
            st["ts"] = time.time()

    def handle_event(self, msg):
        """解析一条 ComfyUI 文本事件（单独暴露便于单测）。"""
        mtype = msg.get("type")
        data = msg.get("data") or {}
        pid = data.get("prompt_id")
        if mtype == "execution_start":
            self._set(pid, stage="loading", node_class="", step=0, steps=0)
        elif mtype == "executing":
            node = data.get("node")
            if node is None:
                self._set(pid, stage="finished", node_class="")
                return
            with self._lock:
                cls = (self._nodes.get(pid) or {}).get(str(node), "")
            stage = classify_node(cls)
            prev = self.snapshot(pid) or {}
            fields = {"stage": stage, "node_class": cls}
            if stage != "sampling" or prev.get("stage") != "sampling":
                fields.update({"step": 0, "steps": 0})
            self._set(pid, **fields)
        elif mtype == "progress":
            try:
                val, mx = int(data.get("value") or 0), int(data.get("max") or 0)
            except (TypeError, ValueError):
                return
            prev = self.snapshot(pid) or {}
            stage = prev.get("stage") if prev.get("stage") in ("sampling", "decoding") else "sampling"
            self._set(pid, stage=stage, step=val, steps=mx)
        elif mtype in ("execution_success",):
            self._set(pid, stage="finished")
        elif mtype in ("execution_error", "execution_interrupted"):
            self._set(pid, stage="error")

    def _loop(self):
        backoff = 1.0
        while not self._stop.is_set():
            try:
                self._ws = _WsClient(self.url)
                self._ws.sock.settimeout(None)
                self.connected = True
                backoff = 1.0
                while not self._stop.is_set():
                    op, payload = self._ws.recv_message()
                    if op == 8:
                        break
                    if op == 2:
                        self.binary_bytes += len(payload)
                        if self.binary_bytes > MAX_BINARY_BYTES:
                            self.last_error = "ComfyUI 正在推送预览图，为节省带宽已停止进度订阅"
                            self.reconnect = False
                            break
                        continue
                    try:
                        self.handle_event(json.loads(payload.decode("utf-8")))
                    except (ValueError, UnicodeDecodeError, AttributeError):
                        continue
            except Exception as e:  # noqa: BLE001
                self.last_error = str(e)
            finally:
                self.connected = False
                if self._ws is not None:
                    self._ws.close()
                    self._ws = None
            if not self.reconnect or self._stop.is_set():
                return
            self._stop.wait(backoff)
            backoff = min(15.0, backoff * 2)
