#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Comfy Studio 本地 Web 工作台与 HTTP API 服务（入口）。

启动：
    .venv/bin/python server.py [--port 8899] [--outputs-dir ./outputs]

代码结构：
    core/     引擎能力（ComfyUI 调用、提示词编译、FFmpeg 合成、存储、算力管理），不依赖 Web 层
    studio/   Web 服务：config / state 为共享配置与状态，jobs / runner 为任务调度，routes/ 为 HTTP 接口
    prompts/  提示词模板与规则包
"""
import argparse
import os
import sys
import threading
from http.server import ThreadingHTTPServer

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from core.asset_library import ensure_asset_dirs, prune_staging, seed_assets  # noqa: E402
from core.comfy_client import DEFAULT_SERVER  # noqa: E402
from core.gpu_manager import GpuManager  # noqa: E402
from core.storage import StudioStorage  # noqa: E402
from studio import config, state  # noqa: E402
from studio.config import BASE_DIR, PRESETS_SFX_DIR, configure_output_paths  # noqa: E402
from studio.handler import Handler  # noqa: E402
from studio.runner import JOB_WORKERS, cloud_worker, compose_worker, worker  # noqa: E402
from studio.state import current_comfy_url, get_store, has_active_gpu_jobs, invalidate_comfy_caps  # noqa: E402


def main(argv=None):
    ap = argparse.ArgumentParser(description="Comfy Studio 本地生图工作台")
    ap.add_argument("--host", default="0.0.0.0", help="监听地址（默认 0.0.0.0）")
    ap.add_argument("--port", type=int, default=8899, help="端口（默认 8899）")
    ap.add_argument("--comfyui", default=None, help="本地 ComfyUI 地址（最低优先级回退，优先读 UI 配置 / LOCAL_COMFYUI_URL）")
    ap.add_argument("--workflow", default=None, help="API 格式 workflow 路径")
    ap.add_argument("--out-dir", default=None, help="出图目录")
    ap.add_argument("--db", default=None, help="SQLite 数据库文件路径")
    ap.add_argument("--outputs-dir", default=None, help="全部输出与资产库根目录（默认 ./outputs，测试可隔离）")
    args = ap.parse_args(argv)

    config.COMFYUI = (os.environ.get("COMFYUI_URL") or "").strip() or args.comfyui or DEFAULT_SERVER
    explicit_local = (os.environ.get("COMFYUI_URL") or "").strip() or (args.comfyui or "")
    config.WORKFLOW_PATH = args.workflow or os.path.join(BASE_DIR, "workflows", "sdxl_image_api.json")
    outputs_root = args.outputs_dir or os.path.join(BASE_DIR, "outputs")
    configure_output_paths(outputs_root)
    if args.out_dir:
        config.OUT_DIR = args.out_dir
    config.DB_PATH = args.db or os.path.join(outputs_root, "studio.db")
    for d in (config.OUT_DIR, config.VIDEO_DIR, config.COMPOSED_DIR, config.AUDIO_DIR, config.TTS_DIR):
        os.makedirs(d, exist_ok=True)

    state.store = StudioStorage(config.DB_PATH)
    state.store.mark_interrupted_on_startup()
    ensure_asset_dirs(config.ASSETS_DIR)
    try:
        seeded = seed_assets(state.store, config.ASSETS_DIR, PRESETS_SFX_DIR, config.OUT_DIR, config.AUDIO_DIR)
        if seeded["sfx"] or seeded["actors"]:
            print("剧组资产库种子迁移：音效 %d 条，演员 %d 位" % (len(seeded["sfx"]), len(seeded["actors"])))
    except Exception as e:  # noqa: BLE001
        print("剧组资产库种子迁移失败（不影响启动）：%s" % e)
    prune_staging(config.STAGING_DIR)

    state.gpu_mgr = GpuManager(
        settings_getter=lambda k, d=None: get_store().get_setting(k, d),
        settings_setter=lambda k, v: get_store().set_setting(k, v),
        activity_probe=has_active_gpu_jobs,
        on_endpoint_changed=invalidate_comfy_caps,
        fallback_local_url=explicit_local,
        tick_sec=float(os.environ.get("GPU_WATCHDOG_TICK_SEC") or 15.0),
    )
    state.gpu_mgr.start_watchdog()
    state.gpu_mgr.resume_after_restart()

    for _ in range(JOB_WORKERS):
        threading.Thread(target=worker, daemon=True).start()
    threading.Thread(target=cloud_worker, daemon=True).start()
    threading.Thread(target=compose_worker, daemon=True).start()
    server = ThreadingHTTPServer((args.host, args.port), Handler)
    print("Comfy Studio 工作台运行在 http://%s:%d" % (args.host, args.port))
    print("本机访问：http://127.0.0.1:%d | ComfyUI：%s" % (args.port, current_comfy_url()))
    print("存储数据库：%s" % config.DB_PATH)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n服务已停止。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
