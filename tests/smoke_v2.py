#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Comfy Studio V2 冒烟测试（纯标准库）：
    python3 tests/smoke_v2.py

在临时目录 + 随机端口启动一份隔离的 server.py（--outputs-dir / --db 全隔离，ComfyUI 指向不可达地址），
覆盖 Phase 1 ~ Phase 4 的后端关键路径；不调用真实 DeepSeek / AutoDL（均注入假实现）。
"""

import json
import math
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
import uuid

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from core.asset_library import compute_rms_windows  # noqa: E402

TMP = tempfile.mkdtemp(prefix="cs_smoke_")
OUTPUTS = os.path.join(TMP, "outputs")
PORT = None
SERVER = None
BASE = ""


def _free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def http(method, path, body=None, headers=None, raw=False, timeout=60):
    data = None
    hdrs = dict(headers or {})
    if body is not None and not isinstance(body, (bytes, bytearray)):
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        hdrs.setdefault("Content-Type", "application/json")
    elif body is not None:
        data = bytes(body)
    req = urllib.request.Request(BASE + path, data=data, method=method, headers=hdrs)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            payload = resp.read()
            ctype = resp.headers.get("Content-Type") or ""
            code = resp.status
    except urllib.error.HTTPError as e:
        payload = e.read()
        ctype = e.headers.get("Content-Type") or ""
        code = e.code
    if raw:
        return code, ctype, payload
    try:
        return code, json.loads(payload.decode("utf-8") or "{}")
    except Exception:  # noqa: BLE001
        return code, {"_raw": payload[:200]}


def make_test_mp4(path, dur=6.0):
    """testsrc 画面 + 1.2s~3.8s 正弦“台词”、其余静音。"""
    subprocess.run([
        "ffmpeg", "-y", "-v", "error",
        "-f", "lavfi", "-i", f"testsrc=size=320x180:rate=24:duration={dur}",
        "-f", "lavfi", "-i", f"aevalsrc='if(between(t,1.2,3.8),0.5*sin(2*PI*440*t),0)':s=48000:d={dur}",
        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", path,
    ], check=True)


def start_server(extra_env=None):
    global PORT, SERVER, BASE  # noqa: PLW0603
    PORT = _free_port()
    BASE = f"http://127.0.0.1:{PORT}"
    env = dict(os.environ)
    env.pop("COMFYUI_URL", None)
    env.update({
        "DEEPSEEK_API_KEY": "", "LLM_API_KEY": "", "AGENT_API_KEY": "",
        "AUTODL_API_TOKEN": "", "LOCAL_COMFYUI_URL": "http://127.0.0.1:9",
        "AGENT_FAKE_LLM": "tests.fake_agent_llm",
        "PYTHONPATH": ROOT,
    })
    env.update(extra_env or {})
    log = open(os.path.join(TMP, "server.log"), "w")
    SERVER = subprocess.Popen(
        [sys.executable, os.path.join(ROOT, "server.py"), "--host", "127.0.0.1", "--port", str(PORT),
         "--outputs-dir", OUTPUTS, "--comfyui", "http://127.0.0.1:9"],
        cwd=TMP, env=env, stdout=log, stderr=subprocess.STDOUT,
    )
    for _ in range(80):
        try:
            with urllib.request.urlopen(BASE + "/api/sfx", timeout=1) as r:
                if r.status == 200:
                    return
        except Exception:  # noqa: BLE001
            time.sleep(0.15)
    raise RuntimeError("server 启动失败，见 " + os.path.join(TMP, "server.log"))


def stop_server():
    if SERVER and SERVER.poll() is None:
        SERVER.terminate()
        try:
            SERVER.wait(timeout=5)
        except subprocess.TimeoutExpired:
            SERVER.kill()


def rms_stats(path):
    w = compute_rms_windows(path, win_ms=100)
    peak = max(w) if w else 0.0
    mean = (sum(v * v for v in w) / len(w)) ** 0.5 if w else 0.0
    return peak, mean


def db(x):
    return 20 * math.log10(max(x, 1e-9))


# ==================== Phase 1 ====================

class P1AssetLibrary(unittest.TestCase):
    def test_01_seed_sfx_and_tables(self):
        code, data = http("GET", "/api/sfx")
        self.assertEqual(code, 200)
        ids = [s["id"] for s in data["sfx"]]
        self.assertIn("sfx_brass_bell", ids)
        self.assertIn("sfx_hector_bell_rapid", ids)
        bell = [s for s in data["sfx"] if s["id"] == "sfx_brass_bell"][0]
        self.assertEqual(bell["name"], "叮叮叔原声按铃（单次）")
        self.assertTrue(bell["url"].startswith("/studio-assets/sfx/"))
        code, ctype, blob = http("GET", bell["url"], raw=True)
        self.assertEqual(code, 200)
        self.assertIn("audio", ctype)
        self.assertGreater(len(blob), 1000)
        code, data = http("GET", "/api/actors")
        self.assertEqual(code, 200)
        self.assertIsInstance(data["actors"], list)

    def test_02_stage_and_extract(self):
        src = os.path.join(TMP, "clip.mp4")
        make_test_mp4(src)
        blob = open(src, "rb").read()
        code, st = http("POST", "/api/actors/stage-media", body=blob,
                        headers={"Content-Type": "application/octet-stream", "X-Filename": "clip.mp4"})
        self.assertEqual(code, 200, st)
        self.assertTrue(st["hasAudio"])
        self.assertAlmostEqual(st["duration"], 6.0, delta=0.3)
        self.assertTrue(st["mediaUrl"].startswith("/studio-assets/staging/"))
        # multipart 上传
        boundary = "----cs" + uuid.uuid4().hex
        mp = (
            f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"clip2.mp4\"\r\n"
            "Content-Type: video/mp4\r\n\r\n"
        ).encode() + blob + f"\r\n--{boundary}--\r\n".encode()
        code, st2 = http("POST", "/api/actors/stage-media", body=mp,
                         headers={"Content-Type": f"multipart/form-data; boundary={boundary}"})
        self.assertEqual(code, 200, st2)
        self.assertTrue(st2["stagedFilename"].endswith(".mp4"))
        self.assertTrue(st2["hasAudio"])

        code, ex = http("POST", "/api/actors/extract-from-media", body={
            "staged_filename": st["stagedFilename"], "extract_frame": True, "frame_sec": 2.5,
            "extract_audio": True, "audio_start_sec": 1.0, "audio_duration_sec": 4.0, "denoise": True,
        })
        self.assertEqual(code, 200, ex)
        img = os.path.join(OUTPUTS, "assets", "actors", ex["imageFilename"])
        wav = os.path.join(OUTPUTS, "assets", "actors", ex["audioFilename"])
        self.assertTrue(os.path.isfile(img))
        self.assertTrue(os.path.isfile(wav))
        probe = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=sample_rate,channels",
                                "-of", "json", wav], capture_output=True, text=True)
        stream = json.loads(probe.stdout)["streams"][0]
        self.assertEqual(int(stream["sample_rate"]), 24000)
        self.assertEqual(int(stream["channels"]), 1)
        code, ctype, _b = http("GET", ex["imageUrl"], raw=True)
        self.assertEqual(code, 200)
        self.assertIn("image", ctype)

        # 建演员 + 旧路由回退
        code, a = http("POST", "/api/actors", body={
            "name": "测试演员", "persona": "冷静", "image_filename": ex["imageFilename"],
            "audio_filename": ex["audioFilename"],
        })
        self.assertEqual(code, 200, a)
        self.assertTrue(a["actor"]["hasVoice"])
        self.assertGreater(a["actor"]["audioDuration"], 3.0)
        code, _ct, _b = http("GET", "/results/" + ex["imageFilename"], raw=True)
        self.assertEqual(code, 200)
        code, _ct, _b = http("GET", "/audio/" + ex["audioFilename"], raw=True)
        self.assertEqual(code, 200)
        code, _d = http("DELETE", "/api/actors/" + a["actor"]["id"])
        self.assertEqual(code, 200)

    def test_03_frontend_assets_not_shadowed(self):
        dist_assets = os.path.join(ROOT, "web", "dist", "assets")
        js = [f for f in os.listdir(dist_assets) if f.endswith(".js")] if os.path.isdir(dist_assets) else []
        if not js:
            self.skipTest("web/dist 尚未构建，跳过 /assets/ 冲突检查")
        code, ctype, body = http("GET", "/assets/" + js[0], raw=True)
        self.assertEqual(code, 200)
        self.assertIn("javascript", ctype)
        code, _d = http("GET", "/studio-assets/actors/" + js[0])
        self.assertEqual(code, 404)

    def test_04_mix_sfx_twice_no_stacking(self):
        vdir = os.path.join(OUTPUTS, "videos")
        os.makedirs(vdir, exist_ok=True)
        vfn = "smoke_mix_v01.mp4"
        make_test_mp4(os.path.join(vdir, vfn))
        code, p = http("POST", "/api/projects", body={
            "title": "混音测试", "shots": [{"uid": "shot_1", "prompt": "x", "videoFilename": vfn,
                                         "narration": "测试字幕", "videoVer": 1}],
        })
        self.assertEqual(code, 200)
        pid = p["project"]["id"]
        body = {"project_id": pid, "shot_uid": "shot_1", "sfx_id": "sfx_brass_bell",
                "mode": "auto_avoid_speech", "volume": 1.55}
        code, r1 = http("POST", "/api/shots/mix-sfx", body=body)
        self.assertEqual(code, 200, r1)
        self.assertTrue(r1["timestamps_ms"])
        # 自动避让：打点不应落在 1.2s~3.8s 的“台词”区间
        for t in r1["timestamps_ms"]:
            self.assertFalse(1200 <= t <= 3800, r1["timestamps_ms"])
        vpath = os.path.join(vdir, vfn)
        self.assertTrue(os.path.isfile(os.path.join(vdir, "smoke_mix_v01__raw.mp4")))
        s1 = rms_stats(vpath)
        code, r2 = http("POST", "/api/shots/mix-sfx", body=body)
        self.assertEqual(code, 200, r2)
        s2 = rms_stats(vpath)
        self.assertLess(abs(db(s1[0]) - db(s2[0])), 1.0)
        self.assertLess(abs(db(s1[1]) - db(s2[1])), 1.0)
        code, proj = http("GET", f"/api/projects/{pid}")
        shot = proj["project"]["shots"][0]
        self.assertEqual(shot["sfxMix"]["sfxId"], "sfx_brass_bell")
        self.assertEqual(shot["videoVer"], 3)


def load_tests(loader, standard_tests, pattern):  # noqa: ARG001
    suite = unittest.TestSuite()
    for case in TEST_CASES:
        suite.addTests(loader.loadTestsFromTestCase(case))
    return suite


TEST_CASES = [P1AssetLibrary]


if __name__ == "__main__":
    ok = False
    start_server()
    try:
        runner = unittest.TextTestRunner(verbosity=2)
        ok = runner.run(load_tests(unittest.defaultTestLoader, None, None)).wasSuccessful()
    finally:
        stop_server()
        if ok:
            shutil.rmtree(TMP, ignore_errors=True)
        else:
            print("保留临时目录供排查：", TMP)
    sys.exit(0 if ok else 1)
