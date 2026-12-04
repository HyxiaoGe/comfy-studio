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
FAKE_BAILIAN = None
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
        "ALIYUN_ACCESS_KEY_ID": "", "ALIYUN_ACCESS_KEY_SECRET": "", "OSS_BUCKET": "", "OSS_RELAY_ENABLED": "0",
        "DASHSCOPE_API_KEY": "fake-dashscope", "DASHSCOPE_BASE_URL": FAKE_BAILIAN.url if FAKE_BAILIAN else "http://127.0.0.1:9",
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

    def test_05_auto_shutdown_disabled_never_shuts_down(self):
        rec = _Recorder()
        rec.settings.update({"idle_timeout_sec": "1", "auto_shutdown_enabled": "0",
                             "autodl_ssh_host": "connect.nmb1.seetacloud.com", "autodl_ssh_port": "16328"})
        mgr = self._mgr(rec)
        self.assertTrue(mgr.ensure_autodl_online(timeout=5))
        self.assertIsNone(mgr.idle_remaining_sec())
        mgr.start_watchdog()
        time.sleep(1.8)
        mgr.stop_watchdog()
        self.assertEqual(mgr.power_state, "online")
        self.assertFalse(any(any("shutdown" in part for part in c) for c in rec.runs))
        self.assertFalse(mgr.status()["autoShutdownEnabled"])

    def test_06_resume_after_restart_reattaches_without_shutdown(self):
        rec = _Recorder()
        rec.settings.update({"autodl_last_online": "1", "autodl_runtime_ssh": "root@connect.nmb1.seetacloud.com:16328",
                             "idle_timeout_sec": "900"})
        mgr = self._mgr(rec)
        self.assertEqual(mgr.power_state, "off")
        self.assertTrue(mgr.resume_after_restart(async_=False))
        self.assertEqual(mgr.power_state, "online")
        self.assertEqual(mgr.get_comfyui_url(), "http://127.0.0.1:18188")
        self.assertGreater(mgr.idle_remaining_sec(), 890)  # 计时从接管时刻重新开始
        self.assertFalse(any(any("shutdown" in part for part in c) for c in rec.runs))
        self.assertIn("16328", rec.popens[-1].cmd)
        # SSH 连不上：标记为关机，不报错、不发关机指令
        rec2 = _Recorder()
        rec2.settings.update({"autodl_last_online": "1", "autodl_runtime_ssh": "root@gone.example.com:1"})
        rec2.runner = lambda cmd, timeout=60: (255, "", "refused")
        mgr2 = self._mgr(rec2)
        mgr2.resume_after_restart(async_=False)
        self.assertEqual(mgr2.power_state, "off")
        self.assertEqual(rec2.settings["autodl_last_online"], "0")
        self.assertIn("未能重新接管", mgr2.last_event["text"])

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
        # 旧项目无 sceneZh 但英文明确写了 griddle / street stall 时，不误伤原摊位设定
        legacy_stall = enforce_h3_rules({"prompt": "Wide shot at a Beijing street stall with iron griddle",
                                         "video_prompt": "Audio: sizzling, no speech"})
        self.assertIn("street stall", legacy_stall["prompt"])
        self.assertEqual(legacy_stall["video_prompt"], "Audio: sizzling")

    def test_01b_patch_project_partial_update(self):
        code, p = http("POST", "/api/projects", body={
            "title": "并发测试", "prefix": "35mm",
            "shots": [{"uid": "s1", "prompt": "a", "sceneZh": ""}, {"uid": "s2", "prompt": "b", "videoFilename": ""}],
        })
        pid = p["project"]["id"]
        # 后台任务（或另一个标签页）先写了 s2 的视频
        code, _ = http("PATCH", f"/api/projects/{pid}", body={"shots": {"upsert": [{"uid": "s2", "videoFilename": "v2.mp4"}]}})
        self.assertEqual(code, 200)
        # 拿着旧数据的浏览器只提交自己改的 s1，不会冲掉 s2 的视频
        code, res = http("PATCH", f"/api/projects/{pid}", body={
            "fields": {"title": "并发测试·改"},
            "shots": {"upsert": [{"uid": "s1", "sceneZh": "老白抬头"}, {"uid": "s3", "prompt": "c"}], "order": ["s3", "s1", "s2"]},
        })
        self.assertEqual(code, 200, res)
        pj = res["project"]
        self.assertEqual(pj["title"], "并发测试·改")
        self.assertEqual(pj["prefix"], "35mm")
        self.assertEqual([s["uid"] for s in pj["shots"]], ["s3", "s1", "s2"])
        self.assertEqual(pj["shots"][1]["sceneZh"], "老白抬头")
        self.assertEqual(pj["shots"][2]["videoFilename"], "v2.mp4")
        code, res = http("PATCH", f"/api/projects/{pid}", body={"shots": {"delete": ["s3"]}})
        self.assertEqual([s["uid"] for s in res["project"]["shots"]], ["s1", "s2"])
        self.assertEqual(http("PATCH", "/api/projects/proj_none", body={"fields": {"title": "x"}})[0], 404)
        self.assertEqual(http("PATCH", f"/api/projects/{pid}", body={"fields": {"shots": []}})[0], 400)
        self.assertEqual(http("PATCH", f"/api/projects/{pid}", body={"shots": {"upsert": {}}})[0], 400)
        self.assertEqual(http("PATCH", f"/api/projects/{pid}", body={"fields": {"rule_packs": ["nope"]}})[0], 400)
        code, res = http("PATCH", f"/api/projects/{pid}", body={"fields": {"rule_packs": ["hutong_jianbing"]}})
        self.assertEqual(res["project"]["rule_packs"], ["hutong_jianbing"])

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
            "title": "编译测试", "dialogue_mode": "dialogue_en", "rule_packs": ["hutong_jianbing"],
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
        self.assertEqual(got["project"]["rule_packs"], ["hutong_jianbing"])
        # 前端自动保存不带 rule_packs 时保留原值
        code, kept = http("POST", "/api/projects", body={"id": pid, "title": "编译测试"})
        self.assertEqual(kept["project"]["rule_packs"], ["hutong_jianbing"])
        # 不启用规则包的项目：煎饼摊专用规则不生效
        code, p2 = http("POST", "/api/projects", body={"title": "普通项目", "ref_images": p["project"]["ref_images"],
                                                       "shots": [{**shot, "uid": "shot_2"}]})
        self.assertEqual(p2["project"]["rule_packs"], [])
        code, res2 = http("POST", "/api/llm/compile-shots", body={
            "project_id": p2["project"]["id"], "shots": [{**shot, "uid": "shot_2", "scene_zh": shot["sceneZh"]}],
        })
        self.assertEqual(code, 200, res2)
        self.assertIn("crepe", res2["shots"][0]["prompt"].lower())
        code, bad = http("POST", "/api/projects", body={"title": "x", "rule_packs": ["no_such_pack"]})
        self.assertEqual(code, 400)
        code, packs = http("GET", "/api/prompt-packs")
        self.assertIn("hutong_jianbing", [x["id"] for x in packs["packs"]])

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


# ==================== Phase 4 ====================

class _FakeCtx:
    def __init__(self, n_shots=6, gpu=None):
        self.proj = {
            "id": "p1", "title": "胡同煎饼奇遇", "mode": "video", "dialogue_mode": "dialogue_en",
            "rule_packs": ["hutong_jianbing"],
            "width": 1344, "height": 768, "prefix": "", "ref_images": [{"name": "老白", "filename": "a.png"}],
            "shots": [{"uid": f"shot_{i + 1}", "sceneZh": f"第{i + 1}镜", "prompt": "p", "duration": 5,
                       "dialogue": "[Character 1]: Hello there"} for i in range(n_shots)],
        }
        self.gpu = gpu or {"activeTarget": "local", "powerState": "off"}
        self.renders = []
        self.mixes = []
        self.msgs = []
        self.compiles = 0

    def get_project(self, pid):  # noqa: ARG002
        return json.loads(json.dumps(self.proj))

    def save_project(self, proj):
        self.proj = proj
        return proj

    def list_actors(self):
        return [{"id": "actor_laobai", "name": "老白", "hasVoice": True, "imageFilename": "a.png",
                 "audioFilename": "w.wav", "audioDuration": 9.5, "persona": "冷峻"}]

    def list_sfx(self):
        return [{"id": "sfx_brass_bell", "name": "按铃", "duration": 0.3}]

    def mix_sfx(self, pid, i0, sfx_id, mode, ts, vol):  # noqa: ARG002
        self.mixes.append((i0, sfx_id))
        return {"shot_uid": self.proj["shots"][i0]["uid"], "sfx_name": "按铃", "timestamps_ms": [180]}

    def render_shots(self, pid, idx0, target, need_wake):  # noqa: ARG002
        self.renders.append((idx0, target, need_wake))
        return {"job_id": f"job{len(self.renders)}", "shot_uids": [self.proj["shots"][i]["uid"] for i in idx0]}

    def compose(self, *a):  # noqa: ARG002
        return {"compose_id": "c1"}

    def gpu_status(self):
        return self.gpu

    def gpu_control(self, action):  # noqa: ARG002
        return self.gpu

    def gpu_estimate(self, n, target, need_wake):
        from core.gpu_manager import GpuManager
        return GpuManager(env={}).estimate(n, target, need_wake)

    def generate_storyboard(self, *a, **kw):  # noqa: ARG002
        return {"shots": []}

    def compile_shots(self, prefix, refs, shots, dm, rule_packs=()):  # noqa: ARG002
        self.compiles += 1
        from tests.fake_agent_llm import compile_llm
        fake = compile_llm([{"role": "system", "content": ""},
                            {"role": "user", "content": "需要编译的镜头：" + json.dumps(
                                [{"uid": s["uid"], "scene_zh": s["scene_zh"], "dialogue": s["dialogue"],
                                  "old_prompt": s["prompt"]} for s in shots])}])
        return {"shots": [dict(c, video_prompt=c["video_prompt"], warnings=[]) for c in fake["shots"]]}

    def add_message(self, pid, role, content, meta=None):
        m = {"id": f"m{len(self.msgs)}", "project_id": pid, "role": role, "content": content, "meta": meta or {}}
        self.msgs.append(m)
        return m

    def list_messages(self, pid):  # noqa: ARG002
        return list(self.msgs)

    def update_message_meta(self, mid, meta):
        for m in self.msgs:
            if m["id"] == mid:
                m["meta"] = meta


def _sse(path, body):
    req = urllib.request.Request(BASE + path, data=json.dumps(body).encode(), method="POST",
                                 headers={"Content-Type": "application/json"})
    events = []
    with urllib.request.urlopen(req, timeout=60) as resp:
        assert "text/event-stream" in resp.headers.get("Content-Type", "")
        ev = None
        for raw in resp:
            line = raw.decode("utf-8").rstrip("\n")
            if line.startswith("event: "):
                ev = line[7:]
            elif line.startswith("data: "):
                events.append((ev, json.loads(line[6:])))
    return events


class P4DirectorAgent(unittest.TestCase):
    def _agent(self, ctx):
        from core.director_agent import DirectorAgent
        from tests.fake_agent_llm import agent_llm
        return DirectorAgent(ctx, llm_call=agent_llm)

    def test_01_guard(self):
        from core.director_agent import evaluate_render_guard
        local = {"activeTarget": "local", "powerState": "off"}
        cloud = {"activeTarget": "autodl", "powerState": "online"}
        self.assertTrue(evaluate_render_guard([5], "current", local, "第5镜重拍一下")["allowed"])
        self.assertFalse(evaluate_render_guard([5], "current", local, "第5镜看看")["allowed"])
        self.assertFalse(evaluate_render_guard([1, 2, 3, 4, 5, 6], "current", cloud, "全片重拍")["allowed"])
        g = evaluate_render_guard([1], "autodl", local, "用4090重拍")
        self.assertFalse(g["allowed"])
        self.assertTrue(g["need_wake"])
        self.assertTrue(evaluate_render_guard([1, 2], "autodl", local, "直接开 4090 跑出来")["allowed"])
        self.assertTrue(evaluate_render_guard([1, 2, 3], "current", local, "直接开拍")["allowed"])
        self.assertTrue(evaluate_render_guard([3], "current", cloud, "", auto_render_single=True)["allowed"])
        self.assertFalse(evaluate_render_guard([3], "autodl", local, "", auto_render_single=True)["allowed"])
        self.assertTrue(evaluate_render_guard([1, 2], "current", local, "", confirmed=True)["allowed"])

    def test_02_single_reshoot_online(self):
        ctx = _FakeCtx(gpu={"activeTarget": "autodl", "powerState": "online"})
        res = self._agent(ctx).run("p1", "重拍这镜", focus_shot_index=3)
        self.assertEqual(res["job_ids"], ["job1"])
        self.assertEqual(ctx.renders, [([2], "autodl", False)])
        self.assertFalse(res["pending_actions"])

    def test_03_full_render_needs_confirmation(self):
        ctx = _FakeCtx()
        events = []
        res = self._agent(ctx).run("p1", "全片重拍", emit=lambda e, d: events.append(e))
        self.assertEqual(ctx.renders, [])
        self.assertEqual(len(res["pending_actions"]), 1)
        act = res["pending_actions"][0]
        self.assertEqual(act["type"], "confirm_render")
        self.assertEqual(act["shot_indices"], [1, 2, 3, 4, 5, 6])
        self.assertEqual(act["target_gpu"], "local")
        for k in ("est_minutes", "est_cost_rmb", "summary", "need_wake_cloud"):
            self.assertIn(k, act)
        self.assertEqual(events, ["tool_start", "tool_done", "pending_action", "assistant_message"])
        out = self._agent(ctx).execute_pending_action("p1", act)
        self.assertEqual(out["job_id"], "job1")
        self.assertEqual(ctx.renders[0][0], [0, 1, 2, 3, 4, 5])

    def test_04_wake_cloud_needs_confirmation(self):
        ctx = _FakeCtx()
        res = self._agent(ctx).run("p1", "开4090把第一镜重拍", focus_shot_index=1)
        self.assertEqual(ctx.renders, [])
        act = [a for a in res["pending_actions"] if a["type"] == "confirm_render"][0]
        self.assertTrue(act["need_wake_cloud"])
        self.assertEqual(act["target_gpu"], "autodl")
        self.assertGreater(act["est_cost_rmb"], 0)
        res2 = self._agent(ctx).run("p1", "直接开 4090 跑出来，开4090")
        self.assertEqual(ctx.renders, [([0], "autodl", True)])
        self.assertTrue(res2["job_ids"])

    def test_05_auto_render_single_fallback_and_revise(self):
        ctx = _FakeCtx(gpu={"activeTarget": "local", "powerState": "off"})
        res = self._agent(ctx).run("p1", "台词没说完加到6秒，叠清脆铃声", focus_shot_index=5, auto_render_single=True)
        self.assertEqual(ctx.proj["shots"][4]["duration"], 6)
        self.assertEqual(ctx.proj["shots"][4]["sceneZh"], "老白拍了一下桌子")
        self.assertFalse(ctx.proj["shots"][4]["promptDirty"])
        self.assertNotIn("crepe", ctx.proj["shots"][4]["prompt"])
        self.assertEqual(ctx.compiles, 1)
        self.assertEqual(ctx.mixes, [(4, "sfx_brass_bell")])
        self.assertEqual(ctx.renders, [([4], "local", False)])  # LLM 没调 render，兜底补调
        self.assertTrue(res["project_updated"])
        self.assertTrue(any("5s→6s" in s["label"] for s in res["summaries"]))

    def test_06_http_sse_chat_and_confirm(self):
        code, p = http("POST", "/api/projects", body={
            "title": "Agent 测试", "mode": "video",
            "shots": [{"uid": f"shot_{i}", "prompt": "Wide shot", "sceneZh": "四合院", "duration": 5}
                      for i in range(1, 7)],
        })
        pid = p["project"]["id"]
        events = _sse("/api/agent/chat", {"project_id": pid, "message": "全片重拍"})
        names = [e for e, _d in events]
        self.assertEqual(names, ["tool_start", "tool_done", "pending_action", "assistant_message", "done"])
        action = [d for e, d in events if e == "pending_action"][0]["action"]
        self.assertEqual(action["shot_indices"], [1, 2, 3, 4, 5, 6])
        code, jobs_before = http("GET", "/api/jobs")
        code, msgs = http("GET", f"/api/agent/messages?project_id={pid}")
        roles = [m["role"] for m in msgs["messages"]]
        self.assertEqual(roles, ["user", "tool_summary", "assistant"])
        code, conf = http("POST", "/api/agent/confirm-action", body={"project_id": pid, "action_id": action["id"]})
        self.assertEqual(code, 200, conf)
        self.assertTrue(conf["job_id"])
        self.assertEqual(len(conf["shot_uids"]), 6)
        code, again = http("POST", "/api/agent/confirm-action", body={"project_id": pid, "action_id": action["id"]})
        self.assertEqual(code, 409)
        code, _st = http("GET", f"/api/status/{conf['job_id']}")
        self.assertEqual(code, 200)
        code, d = http("DELETE", f"/api/agent/messages?project_id={pid}")
        self.assertEqual(code, 200)
        code, msgs = http("GET", f"/api/agent/messages?project_id={pid}")
        self.assertEqual(msgs["messages"], [])

    def test_07_legacy_actor_dedup_on_select(self):
        ctx = _FakeCtx()
        # _FakeCtx.proj["ref_images"] 里已有旧版无 actorId 的 {"name": "老白", "filename": "a.png"}
        agent = self._agent(ctx)
        res = agent._tool_select_project_actors("p1", {"actor_ids": ["actor_laobai"]}, {"project_updated": False})
        self.assertTrue(res["ok"])
        self.assertEqual(len(ctx.proj["ref_images"]), 1)
        self.assertEqual(ctx.proj["ref_images"][0]["actorId"], "actor_laobai")
        self.assertEqual(ctx.proj["ref_images"][0]["persona"], "冷峻")


# ==================== V2.1：渲染/回传流水线 + 实时进度 ====================

class FakeComfy:
    """最小假 ComfyUI：/prompt 排队、后台串行“渲染”并经 /ws 推送进度、/view 慢速回传视频。"""

    def __init__(self, video_path, render_sec=1.2, download_sec=1.5, steps=4, fail_ordinals=(), fail_marker=None):
        import base64 as _b64
        import hashlib as _hl
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
        self.video = open(video_path, "rb").read()
        self.render_sec, self.download_sec, self.steps = render_sec, download_sec, steps
        self.fail_ordinals = set(fail_ordinals)  # 第几个提交的 prompt（从 1 开始）执行报错
        self.fail_marker = fail_marker            # 工作流里包含该字符串的 prompt 执行报错
        self.failing = set()
        self.marker_failed = False
        self.order = []         # 提交顺序的 pid
        self.finished = {}      # pid -> 渲染完成时间
        self.submits = {}       # pid -> ts
        self.view_done = []     # ts
        self.deleted = []
        self.history = {}
        self.queue = []
        self.ws_clients = []
        self.lock = threading.Lock()
        fake = self

        class H(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *a):  # noqa: ARG002
                pass

            def _j(self, obj, code=200):
                b = json.dumps(obj).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(b)))
                self.end_headers()
                self.wfile.write(b)

            def do_GET(self):  # noqa: N802
                path = self.path.split("?", 1)[0]
                if path == "/ws":
                    key = self.headers.get("Sec-WebSocket-Key", "")
                    acc = _b64.b64encode(_hl.sha1((key + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode()).digest())
                    self.send_response(101)
                    self.send_header("Upgrade", "websocket")
                    self.send_header("Connection", "Upgrade")
                    self.send_header("Sec-WebSocket-Accept", acc.decode())
                    self.end_headers()
                    self.wfile.flush()
                    with fake.lock:
                        fake.ws_clients.append(self.wfile)
                    try:
                        while self.rfile.read(1):
                            pass
                    except Exception:  # noqa: BLE001
                        pass
                    with fake.lock:
                        if self.wfile in fake.ws_clients:
                            fake.ws_clients.remove(self.wfile)
                    self.close_connection = True
                elif path == "/":
                    self._j({})
                elif path == "/system_stats":
                    self._j({"devices": [{"name": "cuda:0 NVIDIA GeForce RTX 4090 : x", "vram_total": 24 * 1024 ** 3}]})
                elif path.startswith("/object_info/"):
                    self._j({})
                elif path.startswith("/history/"):
                    pid = path.rsplit("/", 1)[-1]
                    with fake.lock:
                        h = fake.history.get(pid)
                    self._j({pid: h} if h else {})
                elif path == "/view":
                    body = fake.video
                    self.send_response(200)
                    self.send_header("Content-Type", "video/mp4")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    n = 8
                    step = len(body) // n + 1
                    for k in range(n):
                        self.wfile.write(body[k * step:(k + 1) * step])
                        self.wfile.flush()
                        time.sleep(fake.download_sec / n)
                    with fake.lock:
                        fake.view_done.append(time.time())
                else:
                    self._j({"error": "nf"}, 404)

            def do_POST(self):  # noqa: N802
                ln = int(self.headers.get("Content-Length") or 0)
                data = json.loads(self.rfile.read(ln) or b"{}") if ln else {}
                path = self.path.split("?", 1)[0]
                if path == "/prompt":
                    pid = uuid.uuid4().hex
                    with fake.lock:
                        fake.submits[pid] = time.time()
                        fake.order.append(pid)
                        if (fake.fail_marker and fake.fail_marker in json.dumps(data.get("prompt") or {})
                                and not fake.marker_failed):
                            fake.failing.add(pid)
                            fake.marker_failed = True  # 只失败一次，用来测试「补全缺视频」重跑
                        fake.queue.append((pid, data.get("prompt") or {}))
                    self._j({"prompt_id": pid, "number": len(fake.submits)})
                elif path == "/queue":
                    with fake.lock:
                        fake.deleted += data.get("delete") or []
                    self._j({})
                else:
                    self._j({"name": "x.png"})

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.httpd.daemon_threads = True
        self.url = f"http://127.0.0.1:{self.httpd.server_address[1]}"
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        threading.Thread(target=self._executor, daemon=True).start()

    def _send(self, obj):
        payload = json.dumps(obj).encode()
        n = len(payload)
        hdr = bytes([0x81, n]) if n < 126 else bytes([0x81, 126]) + n.to_bytes(2, "big")
        with self.lock:
            for w in list(self.ws_clients):
                try:
                    w.write(hdr + payload)
                    w.flush()
                except Exception:  # noqa: BLE001
                    self.ws_clients.remove(w)

    def _executor(self):
        from core.comfy_progress import classify_node
        while True:
            with self.lock:
                item = self.queue.pop(0) if self.queue else None
            if not item:
                time.sleep(0.05)
                continue
            pid, wf = item
            by_stage = {}
            for nid, node in wf.items():
                by_stage.setdefault(classify_node(node.get("class_type")), nid)
            self._send({"type": "execution_start", "data": {"prompt_id": pid}})
            for stage in ("loading", "encoding", "sampling", "decoding", "saving"):
                nid = by_stage.get(stage)
                if not nid:
                    continue
                self._send({"type": "executing", "data": {"node": nid, "prompt_id": pid}})
                if stage == "sampling":
                    for k in range(1, self.steps + 1):
                        time.sleep(self.render_sec / self.steps)
                        self._send({"type": "progress", "data": {"value": k, "max": self.steps, "prompt_id": pid, "node": nid}})
            self._send({"type": "executing", "data": {"node": None, "prompt_id": pid}})
            with self.lock:
                self.finished[pid] = time.time()
                if self.order.index(pid) + 1 in self.fail_ordinals or pid in self.failing:
                    self.history[pid] = {"status": {"status_str": "error", "completed": False,
                                                    "messages": [["execution_error", {"exception_message": "CUDA out of memory"}]]},
                                         "outputs": {}}
                else:
                    self.history[pid] = {
                        "status": {"status_str": "success", "completed": True, "messages": []},
                        "outputs": {"92": {"images": [{"filename": f"{pid}.mp4", "subfolder": "video", "type": "output"}]}},
                    }

    def close(self):
        self.httpd.shutdown()


class P5PipelineProgress(unittest.TestCase):
    def test_01_ws_event_classification(self):
        from core.comfy_progress import ComfyProgressListener, classify_node
        self.assertEqual(classify_node("UNETLoader"), "loading")
        self.assertEqual(classify_node("KSamplerAdvanced"), "sampling")
        self.assertEqual(classify_node("VAEDecodeTiled"), "decoding")
        self.assertEqual(classify_node("SaveVideo"), "saving")
        lst = ComfyProgressListener("http://127.0.0.1:1", "cid")
        lst.register("p", {"3": {"class_type": "KSampler"}, "9": {"class_type": "SaveVideo"}})
        lst.handle_event({"type": "executing", "data": {"node": "3", "prompt_id": "p"}})
        lst.handle_event({"type": "progress", "data": {"value": 5, "max": 8, "prompt_id": "p"}})
        snap = lst.snapshot("p")
        self.assertEqual((snap["stage"], snap["step"], snap["steps"]), ("sampling", 5, 8))
        lst.handle_event({"type": "executing", "data": {"node": None, "prompt_id": "p"}})
        self.assertEqual(lst.snapshot("p")["stage"], "finished")

    def test_02_pipelined_render_and_live_progress(self):
        clip = os.path.join(TMP, "fake_out.mp4")
        make_test_mp4(clip, dur=2.0)
        fake = FakeComfy(clip, render_sec=1.2, download_sec=1.5)
        try:
            code, _ = http("POST", "/api/gpu/config", body={"local_comfyui_url": fake.url})
            self.assertEqual(code, 200)
            code, p = http("POST", "/api/projects", body={
                "title": "流水线测试", "mode": "video",
                "shots": [{"uid": f"shot_p{i}", "prompt": "Wide shot of a hutong", "duration": 5} for i in range(3)],
            })
            pid = p["project"]["id"]
            code, res = http("POST", "/api/generate-video", body={
                "project_id": pid, "provider": "local",
                "shots": [{"uid": f"shot_p{i}", "prompt": "Wide shot of a hutong", "duration": 5} for i in range(3)],
            })
            self.assertEqual(code, 202, res)
            labels, pcts = set(), []
            deadline = time.time() + 60
            st = {}
            while time.time() < deadline:
                code, st = http("GET", f"/api/status/{res['job_id']}")
                if st.get("progress"):
                    pcts.append(st["progress"]["pct"])
                    for v in st["progress"]["shots"]:
                        labels.add(v["label"])
                if st["status"] in ("done", "failed", "interrupted"):
                    break
                time.sleep(0.15)
            self.assertEqual(st["status"], "done", st.get("error"))
            self.assertEqual(st["done"], 3)
            # 流水线：3 个 prompt 都在第 1 镜回传完成之前就已提交给 ComfyUI
            self.assertEqual(len(fake.submits), 3)
            self.assertLess(max(fake.submits.values()), min(fake.view_done))
            self.assertTrue(any(lbl.startswith("采样 ") and lbl.endswith("/4 步") for lbl in labels), labels)
            self.assertTrue(any(lbl.startswith("回传视频 ") for lbl in labels), labels)
            self.assertEqual(pcts, sorted(pcts), "总进度不应倒退")
            code, got = http("GET", f"/api/projects/{pid}")
            self.assertTrue(all(s.get("videoFilename") for s in got["project"]["shots"]))
            code, h = http("GET", "/api/health")
            self.assertEqual(code, 200)
        finally:
            http("POST", "/api/gpu/config", body={"local_comfyui_url": "http://127.0.0.1:9"})
            fake.close()

class P8JobRobustness(unittest.TestCase):
    """单镜失败隔离、全部失败、同一张卡上的任务按提交顺序串行。"""

    def _run(self, fake, n_shots, title, jobs=1):
        code, _ = http("POST", "/api/gpu/config", body={"local_comfyui_url": fake.url})
        self.assertEqual(code, 200)
        out = []
        for j in range(jobs):
            uids = [f"shot_{title}_{j}_{i}" for i in range(n_shots)]
            code, p = http("POST", "/api/projects", body={
                "title": title, "mode": "video", "shots": [{"uid": u, "prompt": "Wide shot", "duration": 5} for u in uids],
            })
            code, res = http("POST", "/api/generate-video", body={
                "project_id": p["project"]["id"], "provider": "local",
                "shots": [{"uid": u, "prompt": "Wide shot", "duration": 5} for u in uids],
            })
            self.assertEqual(code, 202, res)
            out.append((p["project"]["id"], res["job_id"]))
        finals = []
        for pid, jid in out:
            deadline = time.time() + 90
            while time.time() < deadline:
                code, st = http("GET", f"/api/status/{jid}")
                if st["status"] in ("done", "failed", "interrupted"):
                    break
                time.sleep(0.2)
            code, proj = http("GET", f"/api/projects/{pid}")
            finals.append((st, proj["project"]))
        return finals

    def setUp(self):
        self.clip = os.path.join(TMP, "robust_out.mp4")
        if not os.path.exists(self.clip):
            make_test_mp4(self.clip, dur=1.0)

    def tearDown(self):
        http("POST", "/api/gpu/config", body={"local_comfyui_url": "http://127.0.0.1:9"})

    def test_01_one_failed_shot_does_not_stop_the_batch(self):
        fake = FakeComfy(self.clip, render_sec=0.3, download_sec=0.2, fail_ordinals={2})
        try:
            [(st, proj)] = self._run(fake, 3, "robust1")
        finally:
            fake.close()
        self.assertEqual(st["status"], "done", st)
        self.assertEqual(st["done"], 3)
        self.assertEqual([f["index"] for f in st["failed"]], [1])
        self.assertIn("CUDA out of memory", st["failed"][0]["error"])
        self.assertEqual(st["error"], "1/3 镜失败")
        self.assertEqual(sorted(it["index"] for it in st["items"]), [0, 2])
        self.assertEqual(fake.deleted, [])  # 没有因为一镜失败撤回其余镜头
        shots = proj["shots"]
        self.assertTrue(shots[0]["videoFilename"] and shots[2]["videoFilename"])
        self.assertEqual((shots[1].get("videoFilename") or "", shots[1]["videoStatus"]), ("", "error"))
        self.assertIn("CUDA out of memory", shots[1]["videoError"])
        self.assertEqual(st["progress"]["shots"][1]["stage"], "failed")
        # 重启后从数据库读到的任务也带着失败明细
        code, jobs_list = http("GET", "/api/jobs")
        row = next(j for j in jobs_list["jobs"] if j["id"] == st["id"])
        self.assertEqual([f["index"] for f in row["failed"]], [1])

    def test_02_all_shots_failed_marks_job_failed(self):
        fake = FakeComfy(self.clip, render_sec=0.2, download_sec=0.1, fail_ordinals={1, 2})
        try:
            [(st, proj)] = self._run(fake, 2, "robust2")
        finally:
            fake.close()
        self.assertEqual(st["status"], "failed")
        self.assertTrue(st["error"].startswith("全部 2 镜失败"), st["error"])
        self.assertTrue(all(s["videoStatus"] == "error" for s in proj["shots"]))

    def test_03_jobs_on_same_gpu_do_not_interleave(self):
        fake = FakeComfy(self.clip, render_sec=0.3, download_sec=0.3)
        try:
            finals = self._run(fake, 2, "robust3", jobs=2)
        finally:
            fake.close()
        self.assertEqual([st["status"] for st, _p in finals], ["done", "done"])
        order = fake.order
        self.assertEqual(len(order), 4)
        # 第 2 个任务的首个提交发生在第 1 个任务两镜都渲染完之后（同一张卡串行，按提交顺序）
        self.assertGreater(fake.submits[order[2]], max(fake.finished[order[0]], fake.finished[order[1]]))


class P6OssRelay(unittest.TestCase):
    CFG_ENV = {"ALIYUN_ACCESS_KEY_ID": "AKID", "ALIYUN_ACCESS_KEY_SECRET": "SECRET",
               "OSS_ENDPOINT": "https://oss-cn-shenzhen.aliyuncs.com", "OSS_BUCKET": "ComfyUI-Studio"}

    def _cfg(self):
        from core.oss_relay import get_oss_config
        return get_oss_config(self.CFG_ENV)

    def test_01_presign_v1(self):
        import base64 as b64
        import hashlib as hl
        import hmac as hm
        import urllib.parse as up
        from core.oss_relay import presign_url
        cfg = self._cfg()
        self.assertEqual(cfg["bucket"], "comfyui-studio")
        url = presign_url("PUT", "comfy-relay/a b.mp4", expires_in=600, content_type="video/mp4", cfg=cfg, now=1000)
        u = up.urlsplit(url)
        self.assertEqual(u.netloc, "comfyui-studio.oss-cn-shenzhen.aliyuncs.com")
        self.assertEqual(u.path, "/comfy-relay/a%20b.mp4")
        q = dict(up.parse_qsl(u.query))
        want = b64.b64encode(hm.new(b"SECRET", b"PUT\n\nvideo/mp4\n1600\n/comfyui-studio/comfy-relay/a b.mp4",
                                    hl.sha1).digest()).decode()
        self.assertEqual(q, {"OSSAccessKeyId": "AKID", "Expires": "1600", "Signature": want})

    def test_02_relay_download_and_cleanup(self):
        import core.oss_relay as orl
        cfg = self._cfg()
        cmds, deleted = [], []
        out_dir = tempfile.mkdtemp(dir=TMP)
        entry = {"outputs": {"92": {"images": [{"filename": "x_00001_.mp4", "subfolder": "video", "type": "output"}]}}}
        orig = (orl.download_to, orl.delete_object)
        try:
            orl.download_to = lambda key, path, progress_cb=None, cfg=None: (open(path, "wb").write(b"vid"), path)[1]
            orl.delete_object = lambda key, cfg=None: deleted.append(key) or True
            saved = orl.relay_download_outputs(lambda c, t: (cmds.append(c), (0, "", ""))[1], entry, out_dir,
                                               "job_v01", cfg=cfg)
            self.assertEqual([os.path.basename(x) for x in saved], ["job_v01.mp4"])
            self.assertIn("http://127.0.0.1:8188/view?filename=x_00001_.mp4&subfolder=video&type=output", cmds[0])
            self.assertIn("Signature=", cmds[0])
            self.assertIn("-T", cmds[0])
            self.assertEqual(len(deleted), 1)
            with self.assertRaises(RuntimeError):
                orl.relay_download_outputs(lambda c, t: (7, "", "boom"), entry, out_dir, "job_v02", cfg=cfg)
            self.assertEqual(len(deleted), 2)  # 失败时也清理 OSS 对象
        finally:
            orl.download_to, orl.delete_object = orig

    def test_03_server_falls_back_to_tunnel(self):
        from studio import runner as srv, state

        class _Mgr:
            def is_tunnel_url(self, url):  # noqa: ARG002
                return True

            def remote_exec(self, cmd, timeout=300):  # noqa: ARG002
                return 255, "", "ssh: connect failed"

        orig = (state.gpu_mgr, srv.oss_relay_available, srv.download_outputs)
        try:
            state.gpu_mgr = _Mgr()
            srv.oss_relay_available = lambda: True
            srv.download_outputs = lambda *a, **k: ["/tmp/fallback.mp4"]
            job = {"shot_states": [{"stage": "finished"}]}
            entry = {"outputs": {"1": {"videos": [{"filename": "a.mp4"}]}}}
            self.assertEqual(srv.comfy_download("http://127.0.0.1:18188", entry, TMP, "f", ("videos",), job=job, idx=0),
                             ["/tmp/fallback.mp4"])
            self.assertIn("回退 SSH 隧道", job["transfer_note"])
        finally:
            state.gpu_mgr, srv.oss_relay_available, srv.download_outputs = orig


class FakeBailian:
    """假百炼：千问图像（返回指向自身的图片 URL）与音色设计（返回 base64 wav），记录请求体。"""

    def __init__(self):
        import base64 as _b64
        import io
        import wave
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
        buf = io.BytesIO()
        with wave.open(buf, "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(24000)
            w.writeframes(b"\x00\x00" * 24000 * 6)
        self.wav_b64 = _b64.b64encode(buf.getvalue()).decode()
        png = os.path.join(TMP, "fake_portrait.png")
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=gray:s=270x360",
                        "-frames:v", "1", png], check=True)
        self.png = open(png, "rb").read()
        self.requests = []
        fake = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):  # noqa: ARG002
                pass

            def _j(self, obj):
                b = json.dumps(obj).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(b)))
                self.end_headers()
                self.wfile.write(b)

            def do_GET(self):  # noqa: N802
                self.send_response(200)
                self.send_header("Content-Type", "image/png")
                self.send_header("Content-Length", str(len(fake.png)))
                self.end_headers()
                self.wfile.write(fake.png)

            def do_POST(self):  # noqa: N802
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)))
                fake.requests.append((self.path, self.headers.get("Authorization"), body))
                if self.path.endswith("/aigc/multimodal-generation/generation"):
                    n = body["parameters"]["n"]
                    self._j({"output": {"choices": [{"message": {"content": [
                        {"image": f"{fake.url}/img_{k}.png"} for k in range(n)]}}]}})
                else:
                    self._j({"output": {"voice_id": "qwen-audio-3.1-tts-flash-vd-actor-abc",
                                        "preview_audio": {"data": fake.wav_b64}}})

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.httpd.server_address[1]}"
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()


class P7ActorTemplates(unittest.TestCase):
    def test_01_templates_catalog(self):
        code, d = http("GET", "/api/actor-templates")
        self.assertEqual(code, 200)
        self.assertTrue(d["aiAvailable"])
        self.assertEqual(len(d["templates"]), 16)
        self.assertEqual({t["genre"] for t in d["templates"]}, {"都市", "古装", "通用"})
        self.assertEqual(d["defaultArtStyle"], "bjd3d")
        self.assertEqual([x["value"] for x in d["artStyles"]], ["bjd3d", "anim3d", "photoreal"])
        for t in d["templates"]:
            self.assertTrue(t["appearance"].startswith("人物审美：") and "服装造型：" in t["appearance"], t["id"])
            self.assertNotIn("写实", t["appearance"])
        for t in d["templates"]:
            for k in ("id", "label", "default_name", "role_type", "persona", "appearance", "voice_prompt"):
                self.assertTrue(t.get(k), (t["id"], k))
            self.assertIn(t["role_type"], d["roleTypes"])
            self.assertTrue(15 <= len(t["sample_line"]) <= 200, t["id"])
        self.assertEqual(len({t["id"] for t in d["templates"]}), 16)

    def test_02_seed_actors_tagged_us_drama(self):
        from core.asset_library import seed_assets
        from core.storage import StudioStorage
        d = tempfile.mkdtemp(dir=TMP)
        imgs = os.path.join(d, "images")
        os.makedirs(imgs)
        open(os.path.join(imgs, "TioSalamanca.webp"), "wb").write(b"x")
        st = StudioStorage(os.path.join(d, "t.db"))
        seed_assets(st, os.path.join(d, "assets"), os.path.join(ROOT, "presets", "sfx"), imgs, os.path.join(d, "audio"))
        self.assertEqual(st.get_actor("actor_dingdingshu")["genre"], "美剧同人")
        self.assertEqual(st.get_actor("actor_dingdingshu")["signature_sfx_id"], "sfx_hector_bell_rapid")
        a = st.get_actor("actor_dingdingshu")
        a["genre"] = "通用"
        st.upsert_actor(a)
        seed_assets(st, os.path.join(d, "assets"), os.path.join(ROOT, "presets", "sfx"), imgs, os.path.join(d, "audio"))
        self.assertEqual(st.get_actor("actor_dingdingshu")["genre"], "通用")  # 不覆盖用户修改
        code, a = http("POST", "/api/actors", body={"name": "按铃老人", "signature_sfx_id": "sfx_brass_bell"})
        act = a["actor"]
        self.assertEqual(act["signatureSfxId"], "sfx_brass_bell")
        self.assertEqual(act["signatureSfxName"], "叮叮叔原声按铃（单次）")
        self.assertTrue(act["signatureSfxUrl"].startswith("/studio-assets/sfx/"))
        code, a2 = http("POST", "/api/actors", body={"id": act["id"], "name": "按铃老人"})
        self.assertEqual(a2["actor"]["signatureSfxId"], "sfx_brass_bell")  # 只改名不清空
        http("DELETE", "/api/actors/" + act["id"])

    def test_03_ai_portrait_voice_and_save(self):
        FAKE_BAILIAN.requests.clear()
        code, r = http("POST", "/api/actors/generate-portraits", body={"prompt": "28岁男性，深灰西装", "n": 4})
        self.assertEqual(code, 200, r)
        self.assertEqual(len(r["candidates"]), 4)
        path, auth, body = FAKE_BAILIAN.requests[-1]
        self.assertEqual(auth, "Bearer fake-dashscope")
        self.assertEqual(body["model"], "qwen-image-3.0")
        self.assertEqual(body["parameters"]["size"], "1080*1440")
        text = body["input"]["messages"][0]["content"][-1]["text"]
        self.assertTrue(text.startswith("高级3D精模角色形象，BJD瓷肌质感"), text[:40])  # 默认 3D 精模瓷肌，画风放最前
        self.assertIn("28岁男性，深灰西装", text)
        self.assertTrue(text.endswith("完整露出头部和肩膀，无文字"), text[-30:])  # 构图放最后
        self.assertNotIn("真实皮肤纹理", text)
        self.assertTrue(body["parameters"]["negative_prompt"].startswith("照片，真人摄影"))
        self.assertEqual(r["style"], "bjd3d")
        pick = r["candidates"][1]["filename"]
        code, rc = http("GET", "/api/actors/portrait-candidates")
        self.assertEqual(code, 200)
        listed = [c["filename"] for c in rc["candidates"]]
        self.assertTrue(all(c["filename"] in listed for c in r["candidates"]))  # 刷新后仍能找回
        self.assertEqual(r["model"], "qwen-image-3.0")
        self.assertEqual(r["candidates"][0]["source"], "qwen-image-3.0 · 3D 精模瓷肌")
        self.assertEqual([c for c in rc["candidates"] if c["filename"] == pick][0]["source"], "qwen-image-3.0 · 3D 精模瓷肌")
        stg = os.path.join(OUTPUTS, "assets", "_staging")
        open(os.path.join(stg, "portrait_legacy000000.png"), "wb").write(b"x")
        open(os.path.join(stg, "stylecmp_B_qwen-image-2.1-turbo.png"), "wb").write(b"x")
        code, rc2 = http("GET", "/api/actors/portrait-candidates")
        src = {c["filename"]: c["source"] for c in rc2["candidates"]}
        self.assertEqual(src["portrait_legacy000000.png"], "qwen-image-2.0-pro")
        self.assertEqual(src["stylecmp_B_qwen-image-2.1-turbo.png"], "qwen-image-2.1-turbo")
        code, _ct, blob = http("GET", r["candidates"][1]["url"], raw=True)
        self.assertEqual(code, 200)
        self.assertEqual(blob[:4], b"\x89PNG")
        code, r2 = http("POST", "/api/actors/generate-portraits",
                        body={"mode": "edit", "prompt": "换成古装红色嫁衣", "ref_image_filename": pick, "n": 2})
        self.assertEqual(code, 200, r2)
        content = FAKE_BAILIAN.requests[-1][2]["input"]["messages"][0]["content"]
        self.assertTrue(content[0]["image"].startswith("data:image/png;base64,"))
        self.assertIn("保持角色的脸型、五官", content[-1]["text"])
        self.assertEqual(r2["candidates"][0]["source"], "qwen-image-3.0 · 3D 精模瓷肌 · 换造型")
        code, r3 = http("POST", "/api/actors/generate-portraits", body={"prompt": "x", "style": "photoreal", "n": 1})
        self.assertEqual(r3["style"], "photoreal")
        self.assertIn("仿真人角色形象", FAKE_BAILIAN.requests[-1][2]["input"]["messages"][0]["content"][-1]["text"])
        code, r4 = http("POST", "/api/actors/generate-portraits", body={"prompt": "x", "style": "bogus", "n": 1})
        self.assertEqual(r4["style"], "bjd3d")
        code, bad = http("POST", "/api/actors/design-voice", body={"voice_prompt": "低沉男声", "preview_text": "太短"})
        self.assertEqual(code, 400)
        code, v = http("POST", "/api/actors/design-voice", body={
            "voice_prompt": "28岁男性，低沉有磁性", "preview_text": "这份合同，我只给你三分钟考虑。签，或者从这间办公室消失。"})
        self.assertEqual(code, 200, v)
        self.assertEqual(v["voiceId"], "qwen-audio-3.1-tts-flash-vd-actor-abc")
        self.assertAlmostEqual(v["audioDuration"], 6.0, delta=0.2)
        self.assertEqual(FAKE_BAILIAN.requests[-1][2]["input"]["target_model"], "qwen-audio-3.1-tts-flash")
        code, a = http("POST", "/api/actors", body={
            "name": "顾景深", "persona": "冷峻", "image_filename": pick, "audio_filename": v["audioFilename"],
            "genre": "都市", "role_type": "男主", "gender": "男", "age_group": "青年",
            "appearance": "28岁男性", "voice_prompt": "低沉", "voice_id": v["voiceId"], "template_id": "tpl_ceo",
            "art_style": "bjd3d"})
        self.assertEqual(code, 200, a)
        act = a["actor"]
        self.assertTrue(act["hasVoice"])
        self.assertTrue(act["imageUrl"].startswith("/studio-assets/actors/"))
        self.assertEqual((act["genre"], act["roleType"], act["templateId"], act["voiceId"], act["artStyle"]),
                         ("都市", "男主", "tpl_ceo", v["voiceId"], "bjd3d"))
        self.assertTrue(os.path.isfile(os.path.join(OUTPUTS, "assets", "actors", pick)))
        self.assertEqual(act["imageSource"], "qwen-image-3.0 · 3D 精模瓷肌")
        # 只改名字时不应清空档案字段
        code, a2 = http("POST", "/api/actors", body={"id": act["id"], "name": "顾总"})
        self.assertEqual((a2["actor"]["name"], a2["actor"]["genre"], a2["actor"]["voiceId"]), ("顾总", "都市", v["voiceId"]))
        code, rc = http("GET", f"/api/actors/portrait-candidates?template_id=tpl_ceo&actor_id={act['id']}")
        self.assertTrue([c for c in rc["candidates"] if c["filename"] == pick][0]["used"])
        http("DELETE", "/api/actors/" + act["id"])

    def test_06_candidates_scoped_by_template_and_voices_listed(self):
        code, r = http("POST", "/api/actors/generate-portraits",
                       body={"prompt": "王爷", "template_id": "tpl_prince", "n": 2})
        self.assertEqual(code, 200, r)
        mine = {c["filename"] for c in r["candidates"]}
        code, blank = http("GET", "/api/actors/portrait-candidates?template_id=")
        code, prince = http("GET", "/api/actors/portrait-candidates?template_id=tpl_prince")
        code, ceo = http("GET", "/api/actors/portrait-candidates?template_id=tpl_ceo")
        code, every = http("GET", "/api/actors/portrait-candidates?all=1")
        self.assertEqual({c["filename"] for c in prince["candidates"]}, mine)
        self.assertFalse(mine & {c["filename"] for c in blank["candidates"]})
        self.assertFalse(mine & {c["filename"] for c in ceo["candidates"]})
        self.assertTrue(mine <= {c["filename"] for c in every["candidates"]})
        code, v = http("POST", "/api/actors/design-voice", body={
            "voice_prompt": "低沉威严的青年男声", "preview_text": "本王说过，这王府里，她的话就是本王的话。",
            "template_id": "tpl_prince"})
        self.assertEqual(code, 200, v)
        code, vc = http("GET", "/api/actors/voice-candidates?template_id=tpl_prince")
        hit = [x for x in vc["candidates"] if x["filename"] == v["audioFilename"]]
        self.assertEqual(len(hit), 1)
        self.assertEqual(hit[0]["voicePrompt"], "低沉威严的青年男声")
        self.assertEqual(hit[0]["voiceId"], v["voiceId"])
        code, vb = http("GET", "/api/actors/voice-candidates?template_id=")
        self.assertFalse([x for x in vb["candidates"] if x["filename"] == v["audioFilename"]])
        # 旧版本没有记录的音色归在「空白新建」下，仍能找回
        stg = os.path.join(OUTPUTS, "assets", "_staging")
        shutil.copy(os.path.join(stg, v["audioFilename"]), os.path.join(stg, "voice_vd_legacy0000.wav"))
        code, vb = http("GET", "/api/actors/voice-candidates?template_id=")
        self.assertTrue([x for x in vb["candidates"] if x["filename"] == "voice_vd_legacy0000.wav"])
        # 入库时没传 voice_id，也会从来源记录里补上
        code, a = http("POST", "/api/actors", body={"name": "萧承渊", "image_filename": sorted(mine)[0],
                                                    "audio_filename": v["audioFilename"], "template_id": "tpl_prince"})
        self.assertEqual(a["actor"]["voiceId"], v["voiceId"])
        http("DELETE", "/api/actors/" + a["actor"]["id"])

    def test_07_candidates_scoped_by_actor(self):
        # 一个没有模板的老演员（类似美剧同人）：编辑时看不到「空白新建」的候选，只看给它自己生成的
        code, a = http("POST", "/api/actors", body={"name": "老演员", "image_filename": ""})
        aid = a["actor"]["id"]
        code, blank_new = http("POST", "/api/actors/generate-portraits", body={"prompt": "空白新建的图", "n": 1})
        code, own = http("POST", "/api/actors/generate-portraits",
                         body={"prompt": "换个造型", "actor_id": aid, "n": 1})
        b_fn, o_fn = blank_new["candidates"][0]["filename"], own["candidates"][0]["filename"]
        code, for_actor = http("GET", f"/api/actors/portrait-candidates?template_id=&actor_id={aid}")
        names = {c["filename"] for c in for_actor["candidates"]}
        self.assertIn(o_fn, names)
        self.assertNotIn(b_fn, names)
        code, for_new = http("GET", "/api/actors/portrait-candidates?template_id=")
        names_new = {c["filename"] for c in for_new["candidates"]}
        self.assertIn(b_fn, names_new)
        self.assertNotIn(o_fn, names_new)
        # 新建演员入库后，选中的那张归到它名下，编辑它时仍能看到
        code, n = http("POST", "/api/actors", body={"name": "新角色", "image_filename": b_fn})
        nid = n["actor"]["id"]
        code, for_n = http("GET", f"/api/actors/portrait-candidates?template_id=&actor_id={nid}")
        self.assertIn(b_fn, {c["filename"] for c in for_n["candidates"]})
        code, for_new2 = http("GET", "/api/actors/portrait-candidates?template_id=")
        self.assertNotIn(b_fn, {c["filename"] for c in for_new2["candidates"]})
        http("DELETE", "/api/actors/" + aid)
        http("DELETE", "/api/actors/" + nid)

    def test_04_paid_candidates_kept_7_days(self):
        from core.asset_library import prune_staging
        d = tempfile.mkdtemp(dir=TMP)
        old = time.time() - 3 * 86400
        for fn in ("portrait_a.png", "voice_vd_a.wav", "stg_clip.mp4"):
            fp = os.path.join(d, fn)
            open(fp, "wb").write(b"x")
            os.utime(fp, (old, old))
        prune_staging(d)
        self.assertEqual(sorted(os.listdir(d)), ["portrait_a.png", "voice_vd_a.wav"])

    def test_05_single_image_fallback_when_n_unsupported(self):
        import core.bailian_media as bm
        calls = []

        def fake_post(url, body, key, timeout=180):  # noqa: ARG001
            calls.append(body["parameters"]["n"])
            if body["parameters"]["n"] > 1:
                raise RuntimeError("百炼接口 HTTP 400：InvalidParameter n must be 1")
            return {"output": {"choices": [{"message": {"content": [{"image": "http://x/1.png"}]}}]}}

        orig = (bm._post, bm._download)
        try:
            bm._post, bm._download = fake_post, (lambda u, timeout=120: b"png")
            out = bm.generate_images("x", n=4, seed=10, cfg={"api_key": "k", "base": "http://x", "image_model": "m",
                                                           "voice_model": "v"})
        finally:
            bm._post, bm._download = orig
        self.assertEqual(len(out), 4)
        self.assertEqual(calls, [4, 1, 1, 1, 1])


def load_tests(loader, standard_tests, pattern):  # noqa: ARG001
    suite = unittest.TestSuite()
    for case in TEST_CASES:
        suite.addTests(loader.loadTestsFromTestCase(case))
    return suite


TEST_CASES = [P1AssetLibrary, P2GpuManager, P3PromptCompiler, P4DirectorAgent, P5PipelineProgress, P6OssRelay,
              P7ActorTemplates, P8JobRobustness]


if __name__ == "__main__":
    ok = False
    FAKE_BAILIAN = FakeBailian()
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
