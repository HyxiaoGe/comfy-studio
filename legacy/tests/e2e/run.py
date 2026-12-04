#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""浏览器端到端测试：在临时目录启动隔离服务 + 假 ComfyUI + 假大模型，再用 Playwright 跑 tests/e2e/*.test.mjs。

    npm --prefix frontend run build        # 测的是 web/dist 构建产物
    .venv/bin/python tests/e2e/run.py      # 需要本机安装 Google Chrome（或用 E2E_BROWSER=chromium 配合 npx playwright install）

不调用任何真实的 ComfyUI / 大模型 / 百炼。
"""
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)
from tests.smoke_v2 import FakeComfy, make_test_mp4  # noqa: E402


def _free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def main():
    if not os.path.isfile(os.path.join(ROOT, "web", "dist", "index.html")):
        sys.exit("请先构建前端：npm --prefix frontend run build")
    tmp = tempfile.mkdtemp(prefix="cs_e2e_")
    clip = os.path.join(tmp, "clip.mp4")
    make_test_mp4(clip, dur=1.0)
    fake = FakeComfy(clip, render_sec=0.6, download_sec=0.3, fail_marker="E2E_FAIL_ONCE")
    port = _free_port()
    base = f"http://127.0.0.1:{port}"
    env = dict(os.environ)
    for k in ("DEEPSEEK_API_KEY", "LLM_API_KEY", "DASHSCOPE_API_KEY", "AGENT_API_KEY", "AUTODL_API_TOKEN",
              "ALIYUN_ACCESS_KEY_ID", "DOUBAO_APPID"):
        env[k] = ""
    env.update(COMFYUI_URL=fake.url, LOCAL_COMFYUI_URL=fake.url, AGENT_FAKE_LLM="tests.fake_agent_llm")
    log = open(os.path.join(tmp, "server.log"), "w")
    srv = subprocess.Popen([sys.executable, os.path.join(ROOT, "server.py"), "--host", "127.0.0.1", "--port", str(port),
                            "--outputs-dir", os.path.join(tmp, "outputs")], cwd=tmp, env=env, stdout=log,
                           stderr=subprocess.STDOUT)
    ok = False
    try:
        for _ in range(150):
            try:
                urllib.request.urlopen(base + "/api/sfx", timeout=1)
                break
            except Exception:  # noqa: BLE001
                time.sleep(0.1)
        req = urllib.request.Request(base + "/api/gpu/config", method="POST",
                                     data=json.dumps({"local_comfyui_url": fake.url}).encode(),
                                     headers={"Content-Type": "application/json"})
        urllib.request.urlopen(req, timeout=5)
        test_files = sorted(
            os.path.join(ROOT, "tests", "e2e", f) for f in os.listdir(os.path.join(ROOT, "tests", "e2e"))
            if f.endswith(".test.mjs")
        )
        node_env = dict(os.environ, E2E_BASE=base, NODE_PATH=os.path.join(ROOT, "frontend", "node_modules"))
        r = subprocess.run(["node", "--test", "--test-concurrency=1", *sys.argv[1:], *test_files],
                           cwd=os.path.join(ROOT, "frontend"), env=node_env)
        ok = r.returncode == 0
    finally:
        srv.terminate()
        fake.close()
        log.close()
        if ok:
            shutil.rmtree(tmp, ignore_errors=True)
        else:
            print("保留临时目录供排查（含 server.log）：", tmp)
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
