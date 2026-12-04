#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""进程内共享状态：任务表、队列、锁、存储与算力管理器单例。

store / gpu_mgr 在启动时才赋值，其他模块必须写成 state.store / state.gpu_mgr，不能 from import。
任务表（jobs / compose_jobs）、队列与锁对象本身不会被替换，可以直接 import。
"""
import os
import queue
import threading
import time

from core.comfy_client import probe_comfy_capabilities
from core.storage import StudioStorage
from studio import config


gpu_mgr = None


jobs = {}


jobs_lock = threading.RLock()


job_queue = queue.Queue()


cloud_queue = queue.Queue()


compose_jobs = {}


compose_lock = threading.Lock()


compose_queue = queue.Queue()


store = None


store_lock = threading.Lock()


_caps_cache = {"ts": 0.0, "data": None, "url": ""}


_caps_lock = threading.Lock()


def current_comfy_url():
    """当前活跃 ComfyUI 端点（本地 3060 或 AutoDL 隧道），进程内热切零重启。"""
    if gpu_mgr is not None:
        return gpu_mgr.get_comfyui_url()
    return config.COMFYUI


def invalidate_comfy_caps(_new_url=None):
    with _caps_lock:
        _caps_cache["ts"] = 0.0
        _caps_cache["data"] = None
        _caps_cache["url"] = ""


def get_comfy_caps(force=False, url=None):
    target = (url or current_comfy_url()).rstrip("/")
    now = time.time()
    with _caps_lock:
        if (
            not force
            and _caps_cache["data"] is not None
            and _caps_cache.get("url") == target
            and (now - _caps_cache["ts"]) < 15.0
        ):
            return _caps_cache["data"]
    caps = probe_comfy_capabilities(target)
    with _caps_lock:
        _caps_cache["ts"] = time.time()
        _caps_cache["data"] = caps
        _caps_cache["url"] = target
    return caps


def cached_caps_for_current():
    with _caps_lock:
        if _caps_cache.get("data") is not None and _caps_cache.get("url") == current_comfy_url().rstrip("/"):
            return dict(_caps_cache["data"])
    return {}


def has_active_gpu_jobs():
    """看门狗活跃探针：存在排队/运行中的本地或隧道 ComfyUI 任务（百炼云端任务不算）。"""
    with jobs_lock:
        for j in jobs.values():
            if j.get("status") in ("queued", "running") and j.get("provider") != "bailian":
                return True
    return False


def resolve_h3_megapixels(override_mp=None, caps=None):
    for cand in (override_mp, os.environ.get("H3_MEGAPIXELS")):
        if cand is not None and str(cand).strip() != "":
            try:
                val = float(cand)
                if 0.2 <= val <= 1.5:
                    return round(val, 2)
            except (TypeError, ValueError):
                pass
    if isinstance(caps, dict) and caps.get("recommended_h3_megapixels"):
        return float(caps["recommended_h3_megapixels"])
    return 0.4


def resolve_h3_use_turbo_lora(override_flag=None):
    if isinstance(override_flag, bool):
        return override_flag
    env_val = (os.environ.get("H3_USE_TURBO_LORA") or "").strip().lower()
    if env_val in ("0", "false", "no", "off"):
        return False
    if env_val in ("1", "true", "yes", "on"):
        return True
    return True


def get_store():
    global store  # noqa: PLW0603
    with store_lock:
        if store is None or store.db_path != os.path.abspath(config.DB_PATH):
            store = StudioStorage(config.DB_PATH)
        return store


class FifoLock:
    """先到先得的互斥锁（threading.Lock 唤醒顺序不保证，同一张卡上的任务要按提交顺序跑）。"""

    def __init__(self):
        self._cv = threading.Condition()
        self._next_ticket = 0
        self._serving = 0

    def __enter__(self):
        with self._cv:
            ticket = self._next_ticket
            self._next_ticket += 1
            while ticket != self._serving:
                self._cv.wait()
        return self

    def __exit__(self, *exc):
        with self._cv:
            self._serving += 1
            self._cv.notify_all()
        return False


_endpoint_locks = {}
_endpoint_locks_guard = threading.Lock()


def endpoint_lock(url):
    """同一个 ComfyUI 地址（同一张显卡）上同时只跑一个任务，避免模型来回切换；不同显卡可以并行。"""
    key = (url or "").rstrip("/").lower()
    with _endpoint_locks_guard:
        return _endpoint_locks.setdefault(key, FifoLock())
