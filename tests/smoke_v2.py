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


# ==================== Phase 2 ====================

class _FakeProc:
    def __init__(self, cmd):
        self.cmd = cmd
        self.alive = True
        self.stderr = None

    def poll(self):
        return None if self.alive else 0

    def terminate(self):
        self.alive = False

    def kill(self):
        self.alive = False

    def wait(self, timeout=None):  # noqa: ARG002
        return 0


class _Recorder:
    def __init__(self):
        self.runs = []
        self.popens = []
        self.http_calls = []
        self.settings = {}
        self.pro_status = "shutdown"

    def getter(self, k, d=None):
        return self.settings.get(k, d)

    def setter(self, k, v):
        self.settings[k] = v

    def runner(self, cmd, timeout=60):  # noqa: ARG002
        self.runs.append(cmd)
        return 0, "", ""

    def popen(self, cmd):
        p = _FakeProc(cmd)
        self.popens.append(p)
        return p

    def http(self, method, url, headers=None, body=None, timeout=20):  # noqa: ARG002
        self.http_calls.append((url.rsplit("/", 1)[-1], headers, body))
        action = url.rsplit("/", 1)[-1]
        if action == "power_on":
            self.pro_status = "running"
            return {"code": "Success", "data": None}
        if action == "power_off":
            self.pro_status = "shutdown"
            return {"code": "Success"}
        if action == "list":
            return {"code": "Success", "data": {"list": [{
                "uuid": "pro-abc123", "status": self.pro_status,
                "ssh_command": "ssh -p 41234 root@connect.westb.seetacloud.com",
            }]}}
        raise AssertionError(url)


class P2GpuManager(unittest.TestCase):
    def _mgr(self, rec, **kw):
        from core.gpu_manager import GpuManager
        return GpuManager(
            settings_getter=rec.getter, settings_setter=rec.setter, activity_probe=lambda: False,
            http=rec.http, runner=rec.runner, popen=rec.popen, health_check=lambda url: True,
            tick_sec=0.2, env={}, boot_poll_sec=0.05, tunnel_wait_sec=2, power_on_wait_sec=3, **kw,
        )

    def test_01_parse_ssh(self):
        from core.gpu_manager import parse_ssh_command
        self.assertEqual(parse_ssh_command("ssh -p 28670 root@connect.nmb1.seetacloud.com"),
                         {"host": "connect.nmb1.seetacloud.com", "port": 28670, "user": "root"})
        self.assertEqual(parse_ssh_command("  ssh -o X=1 -p 22 ubuntu@10.0.0.8")["user"], "ubuntu")
        self.assertIsNone(parse_ssh_command("hello world"))

    def test_02_manual_ssh_watchdog_idle_shutdown(self):
        rec = _Recorder()
        rec.settings.update({"idle_timeout_sec": "2", "local_comfyui_url": "http://192.168.1.250:8188"})
        changed = []
        mgr = self._mgr(rec, on_endpoint_changed=lambda u: changed.append(u))
        mgr.update_config({"ssh_command": "ssh -p 28670 root@connect.nmb1.seetacloud.com"})
        self.assertEqual(rec.settings["autodl_ssh_port"], "28670")
        self.assertEqual(mgr.autodl_mode(), "manual_ssh")
        self.assertTrue(mgr.ensure_autodl_online(timeout=5))
        self.assertEqual(mgr.get_comfyui_url(), "http://127.0.0.1:18188")
        self.assertEqual(mgr.status()["activeTarget"], "autodl")
        tunnel = rec.popens[-1]
        self.assertIn("-N", tunnel.cmd)
        self.assertIn("127.0.0.1:18188:127.0.0.1:8188", tunnel.cmd)
        self.assertTrue(any("/opt/comfy_h3/ensure_comfy.sh" in c for c in rec.runs[0]))
        mgr.start_watchdog()
        deadline = time.time() + 4
        while time.time() < deadline and mgr.power_state != "off":
            time.sleep(0.1)
        mgr.stop_watchdog()
        self.assertEqual(mgr.power_state, "off")
        self.assertEqual(mgr.active_target, "local")
        self.assertEqual(mgr.get_comfyui_url(), "http://192.168.1.250:8188")
        self.assertTrue(any(any("shutdown -h now" in part for part in c) for c in rec.runs))
        self.assertFalse(tunnel.alive)
        self.assertIn("闲置满", mgr.last_event["text"])
        self.assertIn("http://192.168.1.250:8188", changed)

    def test_03_pro_api_flow_and_masking(self):
        rec = _Recorder()
        rec.settings.update({"autodl_mode": "pro_api", "autodl_api_token": "tok_secret_9xyz",
                             "autodl_pro_instance_uuid": "pro-abc123"})
        mgr = self._mgr(rec)
        self.assertEqual(mgr.config_view()["autodlApiToken"], "****9xyz")
        mgr.update_config({"autodl_api_token": "****9xyz"})  # 回传脱敏值不覆盖
        self.assertEqual(rec.settings["autodl_api_token"], "tok_secret_9xyz")
        self.assertTrue(mgr.ensure_autodl_online(timeout=5))
        actions = [c[0] for c in rec.http_calls]
        self.assertEqual(actions[0], "power_on")
        self.assertIn("list", actions)
        self.assertEqual(rec.http_calls[0][1]["Authorization"], "tok_secret_9xyz")
        self.assertEqual(rec.http_calls[0][2], {"instance_uuid": "pro-abc123", "payload": "gpu"})
        self.assertIn("-p", rec.popens[-1].cmd)
        self.assertIn("41234", rec.popens[-1].cmd)
        mgr.extend_idle(900)
        self.assertGreater(mgr.idle_remaining_sec(), 900)
        mgr.shutdown_cloud()
        self.assertEqual(rec.http_calls[-1][0], "power_off")
        self.assertEqual(mgr.power_state, "off")
        minutes, rmb = mgr.estimate(6, "autodl", True)
        self.assertEqual(minutes, 16)
        self.assertAlmostEqual(rmb, 0.65, delta=0.02)

    def test_04_http_gpu_api(self):
        code, st = http("GET", "/api/gpu/status")
        self.assertEqual(code, 200, st)
        self.assertEqual(st["activeTarget"], "local")
        self.assertEqual(st["powerState"], "off")
        self.assertEqual(st["idleTimeoutSec"], 900)
        code, st = http("POST", "/api/gpu/config", body={
            "ssh_command": "ssh -p 28670 root@connect.nmb1.seetacloud.com", "autodl_api_token": "abcdefgh1234",
        })
        self.assertEqual(code, 200, st)
        self.assertEqual(st["sshCommandHint"], "ssh -p 28670 root@connect.nmb1.seetacloud.com")
        self.assertEqual(st["config"]["autodlApiToken"], "****1234")
        self.assertNotIn("abcdefgh1234", json.dumps(st))
        code, h = http("GET", "/api/health")
        self.assertEqual(code, 200)
        self.assertEqual(h["gpu"]["activeTarget"], "local")
        code, bad = http("POST", "/api/gpu/config", body={"ssh_command": "nonsense"})
        self.assertEqual(code, 400)


# ==================== Phase 3 ====================

class P3PromptCompiler(unittest.TestCase):
    def test_01_prompt_rules(self):
        from core.prompt_rules import enforce_h3_rules, fix_crepe, recommend_duration, sanitize_audio_clause
        self.assertEqual(
            sanitize_audio_clause("x. Audio: crisp metallic brass desk bell ringing, courtyard breeze, distant chatter, no speech"),
            "x. Audio: crisp metallic brass desk bell ringing, courtyard breeze",
        )
        self.assertEqual(sanitize_audio_clause("Audio: dialogue"), "Audio: ambient room tone")
        out = fix_crepe("he flips a crepe on the griddle at the street stall", "四合院")
        self.assertNotRegex(out.lower(), r"crepe|griddle|stall")
        self.assertIn("crispy golden Beijing jianbing", out)
        self.assertIn("crepe", fix_crepe("a crepe", "胡同口煎饼摊"))
        fourteen = "[Character 1]: " + " ".join(["word"] * 14)
        self.assertEqual(recommend_duration(fourteen, 5), 6)
        self.assertEqual(recommend_duration("[Character 1]: " + " ".join(["w"] * 17), 5), 7)
        self.assertEqual(recommend_duration("[Character 1]: short line", 8), 8)  # 只增不减
        r = enforce_h3_rules({"prompt": "图库 eats", "video_prompt": "", "dialogue": "图库 -> 叮叮叔: What is it Tio?",
                              "duration": 5}, [{"slot": 3, "name": "图库"}, {"slot": 4, "name": "叮叮叔"}])
        self.assertEqual(r["dialogue"], "[Character 3] -> [Character 4]: What is it Tio?")
        self.assertEqual(r["prompt"], "[Character 3] eats")

    def test_02_legacy_project_loads(self):
        code, p = http("POST", "/api/projects", body={
            "title": "第1集（旧）", "dialogue_mode": "dialogue_en",
            "shots": [{"uid": "shot_1", "prompt": "Wide shot of hutong", "narration": "胡同里",
                       "dialogue": "[Character 1]: Yo"}],
        })
        self.assertEqual(code, 200)
        code, got = http("GET", f"/api/projects/{p['project']['id']}")
        self.assertEqual(code, 200)
        self.assertNotIn("sceneZh", got["project"]["shots"][0])

    def test_03_compile_shots_with_fake_llm(self):
        code, p = http("POST", "/api/projects", body={
            "title": "编译测试", "dialogue_mode": "dialogue_en",
            "ref_images": [{"name": "老白", "filename": "a.png"}, {"name": "小粉", "filename": "b.png"},
                           {"name": "图库", "filename": "c.png"}, {"name": "叮叮叔", "filename": "d.png"}],
            "shots": [{"uid": "shot_1", "sceneZh": "四合院木桌旁，图库举起煎饼，叮叮叔狂按铜铃", "promptDirty": True,
                       "dialogue": "[Character 3] -> [Character 4]: What is it Tio? Come on, tell me what is wrong old man",
                       "duration": 5}],
        })
        pid = p["project"]["id"]
        shot = p["project"]["shots"][0]
        code, res = http("POST", "/api/llm/compile-shots", body={
            "project_id": pid, "shots": [{**shot, "scene_zh": shot["sceneZh"]}],
        })
        self.assertEqual(code, 200, res)
        c = res["shots"][0]
        self.assertNotIn("crepe", c["prompt"].lower())
        self.assertNotRegex(c["video_prompt"].split("Audio:")[-1], r"chatter|speech")
        self.assertEqual(c["recommended_duration"], 6)
        code, got = http("GET", f"/api/projects/{pid}")
        s = got["project"]["shots"][0]
        self.assertFalse(s["promptDirty"])
        self.assertEqual(s["duration"], 6)
        self.assertIn("jianbing", s["prompt"])

    def test_04_generate_video_auto_compile_hook(self):
        code, p = http("POST", "/api/projects", body={
            "title": "钩子测试", "shots": [{"uid": "shot_9", "sceneZh": "律所里老白敲桌子", "promptDirty": True}],
        })
        pid = p["project"]["id"]
        code, res = http("POST", "/api/generate-video", body={
            "project_id": pid, "provider": "local", "dialogue_mode": "dialogue_en",
            "shots": [{"uid": "shot_9", "prompt": "", "scene_zh": "律所里老白敲桌子", "prompt_dirty": True}],
        })
        self.assertEqual(code, 202, res)
        self.assertTrue(res["job_id"])
        self.assertEqual(len(res["compiled_shots"]), 1)
        code, got = http("GET", f"/api/projects/{pid}")
        self.assertFalse(got["project"]["shots"][0]["promptDirty"])

    def test_05_dialogue_roundtrip_node(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("未安装 node")
        r = subprocess.run([node, os.path.join(ROOT, "tests", "dialogue_roundtrip.mjs")],
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)


def load_tests(loader, standard_tests, pattern):  # noqa: ARG001
    suite = unittest.TestSuite()
    for case in TEST_CASES:
        suite.addTests(loader.loadTestsFromTestCase(case))
    return suite


TEST_CASES = [P1AssetLibrary, P2GpuManager, P3PromptCompiler]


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
