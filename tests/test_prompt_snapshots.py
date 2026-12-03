#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
提示词快照测试：锁定当前所有提示词拼装的输出，作为提示词外置（TOML）重构的安全网。

    .venv/bin/python -m unittest tests.test_prompt_snapshots
    UPDATE_SNAPSHOTS=1 .venv/bin/python -m unittest tests.test_prompt_snapshots   # 有意变更后重新生成

快照存放在 tests/snapshots/<case>.txt。缺失的快照会自动生成并让该用例失败一次，提醒检查后提交。
所有 LLM 调用均被拦截，不会发出任何网络请求。
"""
import json
import os
import sys
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from core import llm_client  # noqa: E402
from core.bailian_media import STYLE_PRESETS, build_portrait_prompt  # noqa: E402
from core.director_agent import DirectorAgent  # noqa: E402
from core.image_runner import _sanitize_kontext_scene_prompt  # noqa: E402
from core.prompt_rules import enforce_h3_rules  # noqa: E402
from core.video_runner import (  # noqa: E402
    build_video_prompt,
    plan_h3_shot_dialogue,
    select_shot_active_refs,
)

SNAP_DIR = os.path.join(ROOT, "tests", "snapshots")
UPDATE = os.environ.get("UPDATE_SNAPSHOTS") == "1"


def _dump(obj):
    return json.dumps(obj, ensure_ascii=False, indent=2, sort_keys=True)


# ---------------------------------------------------------------------------
# 共享夹具
# ---------------------------------------------------------------------------

REFS_4 = [
    {"filename": "walt.webp", "name": "老白", "audioFilename": "walt_ref.wav",
     "persona": "沉稳冷峻、说话克制严谨、冷幽默权威感"},
    {"filename": "jesse.webp", "name": "小粉", "audioFilename": "jesse_ref.wav",
     "persona": "美式街头青年口吻，常带 Yo / man"},
    {"filename": "tuco.webp", "name": "图库", "audioFilename": "tuco_ref.wav",
     "persona": "暴躁神经质、口头禅 Tight! Tight! Tight!"},
    {"filename": "tio.webp", "name": "叮叮叔", "audioFilename": "",
     "persona": "坐轮椅的倔强老人，从不开口说话，只靠狂按桌上的黄铜铃表达"},
]


# 规则包机制上线前的项目默认启用的规则包：旧用例用它验证输出逐字不变
LEGACY = ("hutong_jianbing",)


def r2v_pipeline(refs, prompt, video_prompt="", dialogue="", motion="static", prefix="",
                 duration=5.0, dialogue_lang="", packs=LEGACY):
    """复刻 server.new_video_job 中 local_r2v 的调用链。"""
    clean_refs, labels, audio_map = [], [], {}
    for r in refs:
        clean_refs.append(r["filename"])
        slot = len(clean_refs)
        labels.append(r["name"])
        if r.get("audioFilename"):
            audio_map[slot] = r["audioFilename"]
    shot_refs, shot_labels, shot_aud, p, vp, dlg = select_shot_active_refs(
        clean_refs, ref_labels=labels, char_audio_map=audio_map,
        prompt=prompt, video_prompt=video_prompt, dialogue=dialogue,
    )
    audio_files = []
    if dlg.strip() and shot_aud:
        plan = plan_h3_shot_dialogue(dlg, dialogue_lang=dialogue_lang, ref_labels=shot_labels,
                                     ref_count=len(shot_refs), char_audio_map=shot_aud)
        audio_files = plan["shot_audio_filenames"]
    text = build_video_prompt(
        base_prompt=p, video_prompt=vp, motion=motion, prefix=prefix, has_first_frame=False,
        target_engine="local_r2v", ref_labels=shot_labels, ref_count=len(shot_refs),
        duration=duration, dialogue=dlg, dialogue_lang=dialogue_lang, char_audio_map=shot_aud,
        rule_packs=packs,
    )
    meta = {"ref_images": shot_refs, "ref_labels": shot_labels, "ref_audios": audio_files}
    return f"{text}\n\n----- meta -----\n{_dump(meta)}"


def _packable(fn):
    """用例默认用 LEGACY 规则包运行；default_* 用例通过 __wrapped__(()) 复用同一输入、不启用规则包。"""
    def run():
        return fn(LEGACY)
    run.__wrapped__ = fn
    return run


FIXED_LLM_CFG = {"api_key": "sk-test", "base_url": "https://llm.invalid", "model": "fake-model"}


class _FakeResp:
    def __init__(self, content):
        self._body = json.dumps({
            "model": "fake-model",
            "choices": [{"message": {"content": json.dumps(content, ensure_ascii=False)}}],
        }).encode("utf-8")

    def read(self):
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def capture_llm(fn, fake_content, **kwargs):
    """调用 llm_client 的函数，拦截 HTTP 请求，返回 (发送的 messages, 函数返回值)。"""
    sent = []

    def fake_urlopen(req, timeout=None):  # noqa: ARG001
        payload = json.loads(req.data.decode("utf-8"))
        sent.append({k: payload[k] for k in ("messages", "temperature") if k in payload})
        return _FakeResp(fake_content)

    with mock.patch.object(llm_client, "get_llm_config", return_value=dict(FIXED_LLM_CFG)), \
            mock.patch.object(llm_client.urllib.request, "urlopen", side_effect=fake_urlopen):
        result = fn(**kwargs)
    return sent, result


def render_messages(sent, result=None):
    parts = []
    for call_no, call in enumerate(sent, 1):
        parts.append(f"===== call {call_no} (temperature={call.get('temperature')}) =====")
        for m in call["messages"]:
            parts.append(f"----- {m['role']} -----\n{m['content']}")
    if result is not None:
        parts.append(f"===== result =====\n{_dump(result)}")
    return "\n".join(parts)


FAKE_STORYBOARD = {
    "title": "胡同煎饼",
    "prefix": "Cinematic live-action 35mm film look, warm morning sunlight, no text",
    "negative_prompt": "blurry, low quality",
    "shots": [
        {
            "scene_zh": "四合院木桌旁，图库举起煎饼，叮叮叔狂按铜铃",
            "prompt": "Medium shot of [Character 3] lifting a crepe at a wooden table in a courtyard",
            "video_prompt": "[0s-2s] [Character 3] lifts the crepe; [2s-5s] [Character 4] rings the bell. "
                            "Audio: brass desk bell ringing, courtyard breeze, people chatter, no speech",
            "dialogue": "[Character 3] -> [Character 4]: What is it Tio? Tell me, tell me right now please!",
            "narration": "图库：怎么了叔？",
            "motion": "zoom_in",
            "duration": 5,
        },
        {
            "scene_zh": "",
            "prompt": "Wide shot of a hutong street stall with a sizzling griddle",
            "video_prompt": "Both men walk past the stall. Audio: sizzling griddle",
            "dialogue": "",
            "narration": "",
            "motion": "spin",
            "duration": "abc",
        },
    ],
}


class FakeAgentCtx:
    def get_project(self, pid):
        return {
            "id": pid, "title": "胡同煎饼 第3集", "width": 768, "height": 1344,
            "mode": "video", "dialogue_mode": "dialogue_zh",
            "ref_images": REFS_4[2:],
            "shots": [
                {"uid": "s1", "duration": 5, "motion": "zoom_in", "videoStatus": "ready", "videoDuration": 5.2,
                 "sceneZh": "四合院里图库举起煎饼", "dialogue": "[Character 1] -> [Character 2]: 叔，您尝尝！",
                 "narration": "叔，您尝尝！", "sfxMix": {"sfxName": "黄铜按铃"}},
                {"uid": "s2", "duration": 6, "motion": "static", "sceneZh": "",
                 "prompt": "Close-up of [Character 2] staring with wide eyes in a courtyard", "dialogue": ""},
            ],
        }

    def gpu_status(self):
        return {"activeTarget": "local", "powerState": "off"}

    def list_actors(self):
        return [{"id": "actor_tuco", "name": "图库", "hasVoice": True, "persona": "暴躁"},
                {"id": "actor_tio", "name": "叮叮叔", "hasVoice": False, "persona": ""}]

    def list_sfx(self):
        return [{"id": "sfx_brass_bell", "name": "黄铜按铃", "duration": 0.42}]


# ---------------------------------------------------------------------------
# 用例：name -> 生成快照文本的函数
# ---------------------------------------------------------------------------

CASES = {
    # ---- H3 Ref2VA（local_r2v）----
    "r2v_single_speaker_en": lambda: r2v_pipeline(
        REFS_4[:1],
        prompt="Medium close-up of [Character 1] at a desk in a dim lab, blurred steel shelves in background",
        video_prompt="[0s-2s] [Character 1] slowly raises his head; [2s-5s] stares coldly. Audio: lab equipment hum",
        dialogue="[Character 1]: Say my name.", motion="zoom_in",
    ),
    "r2v_two_person_arrow_table": lambda: r2v_pipeline(
        REFS_4[:2],
        prompt="Medium two-shot of [Character 1] and [Character 2] at a wooden table in a courtyard",
        video_prompt="[Character 2] leans forward with hands in pockets. Audio: courtyard breeze, distant chatter",
        dialogue="[Character 1] -> [Character 2]: We need to cook. | [Character 2] -> [Character 1]: Yo, Mr. White!",
        motion="pan_left",
    ),
    "r2v_silent_partner_action": _packable(lambda packs: r2v_pipeline(
        REFS_4,
        prompt="Medium shot of [Character 3] and [Character 4] at a wooden table in a Beijing courtyard",
        video_prompt="[Character 4] rings the brass desk bell furiously. "
                     "Audio: crisp metallic brass desk bell ringing, courtyard breeze, murmuring crowd",
        dialogue="[Character 3] -> [Character 4]: What is it Tio?",
        motion="zoom_in",
        packs=packs,
    )),
    "r2v_stall_scene": _packable(lambda packs: r2v_pipeline(
        REFS_4[:2],
        prompt="Wide shot from behind of [Character 1] and [Character 2] walking past a street stall "
               "with a sizzling griddle making crepe, pointing at the food",
        video_prompt="Both men walking forward. Audio: sizzling griddle, vendor calls",
        dialogue="[Character 2]: Yo, this smells amazing, man!",
        motion="pan_right",
        packs=packs,
    )),
    "r2v_no_dialogue": lambda: r2v_pipeline(
        REFS_4[:2],
        prompt="[Character 1] and [Character 2] chatting on a bench in a hutong alley",
        video_prompt="They keep talking quietly. Audio: no speech, bicycle bells",
        motion="static",
    ),
    "r2v_zh_dialogue_by_name": lambda: r2v_pipeline(
        REFS_4[:2],
        prompt="Medium shot of 老白 and 小粉 in a car interior at night",
        dialogue="老白 -> 小粉: 我们得谈谈。",
        dialogue_lang="zh",
    ),
    "r2v_custom_style_prefix": lambda: r2v_pipeline(
        REFS_4[:1],
        prompt="Medium shot of [Character 1] in a modern office",
        dialogue="[Character 1]: 今天必须签。",
        prefix="3D BJD porcelain doll style, soft studio lighting, no text, no watermark",
        dialogue_lang="zh",
    ),
    "r2v_no_refs_named": lambda: r2v_pipeline(
        REFS_4[:3],
        prompt="A busy night market in Beijing with lanterns",
        motion="pan_left",
    ),
    # ---- 新项目默认（不启用任何规则包）：摊位锚点、煎饼改写、剧集示例词都不应出现 ----
    "default_r2v_stall_scene": lambda: CASES["r2v_stall_scene"].__wrapped__(()),
    "default_r2v_silent_partner_action": lambda: CASES["r2v_silent_partner_action"].__wrapped__(()),
    "default_r2v_table_walking": lambda: r2v_pipeline(
        REFS_4[:2],
        prompt="Medium shot of [Character 1] and [Character 2] walking toward a desk in an office",
        dialogue="[Character 1] -> [Character 2]: Sign it.", motion="zoom_in", packs=(),
    ),
    "legacy_r2v_table_walking": lambda: r2v_pipeline(
        REFS_4[:2],
        prompt="Medium shot of [Character 1] and [Character 2] walking toward a desk in an office",
        dialogue="[Character 1] -> [Character 2]: Sign it.", motion="zoom_in",
    ),
    "default_enforce_rules_courtyard_crepe": lambda: _dump(enforce_h3_rules({
        "prompt": "老白 eats a crepe at a table in a courtyard",
        "video_prompt": "小粉 flips a crepe on the griddle. Audio: sizzling, dialogue, people chatter",
        "dialogue": "老白 -> 小粉: This jianbing is the best thing I have eaten in a very long time, Jesse.",
        "scene_zh": "四合院里老白吃煎饼",
        "duration": 5,
    }, llm_client.build_ref_slots(REFS_4[:2]))),
    "default_llm_storyboard_dialogue_en_refs": lambda: render_messages(*capture_llm(
        llm_client.generate_storyboard, FAKE_STORYBOARD,
        idea="霸总在会议室甩出合同", shot_count=2, mode="video",
        ref_images=REFS_4[:2], dialogue_mode="dialogue_en",
    )),
    "default_llm_compile_shots": lambda: _render_compile("compile", packs=()),
    # ---- H3 Base（local_i2v / local_t2v）----
    "h3_i2v_first_frame_dialogue": lambda: build_video_prompt(
        base_prompt="Two friends standing at a noodle stand", video_prompt="",
        motion="zoom_in", has_first_frame=True, target_engine="local_i2v",
        dialogue="[Character 1]: Let's eat. | [Character 2]: Finally!", ref_count=2, rule_packs=LEGACY,
    ),
    "h3_t2v_no_dialogue": lambda: build_video_prompt(
        base_prompt="A cat sleeping on a windowsill", video_prompt="The cat stretches slowly. Audio: rain",
        motion="", prefix="watercolor picture book style", target_engine="local_t2v", rule_packs=LEGACY,
    ),
    # ---- 百炼万相 ----
    "bailian_r2v_two_refs": lambda: build_video_prompt(
        base_prompt="", video_prompt="[Character 1] hands a box to [Character 2]",
        motion="pan_right", target_engine="bailian_r2v", ref_labels=["老白", "小粉"], ref_count=2, rule_packs=LEGACY,
    ),
    "bailian_i2v_first_frame": lambda: build_video_prompt(
        base_prompt="A girl standing in a flower field", video_prompt="",
        motion="static", has_first_frame=True, target_engine="bailian_i2v", dialogue="Hello", rule_packs=LEGACY,
    ),
    "bailian_t2v_prefix": lambda: build_video_prompt(
        base_prompt="A dragon flying over mountains", prefix="Chinese ink painting",
        motion="zoom_out", target_engine="bailian_t2v", rule_packs=LEGACY,
    ),
    # ---- 对白规划 / 规则修正 ----
    "plan_dialogue_three_turns": lambda: _dump(plan_h3_shot_dialogue(
        "老白 -> 小粉: Listen. | 小粉: Yo what? | [Character 3]: Tight! Tight!",
        ref_labels=["老白", "小粉", "图库"], ref_count=3,
        char_audio_map={1: "walt.wav", 2: "jesse.wav", 3: "tuco.wav"},
    )),
    "enforce_rules_courtyard_crepe": lambda: _dump(enforce_h3_rules({
        "prompt": "老白 eats a crepe at a table in a courtyard",
        "video_prompt": "小粉 flips a crepe on the griddle. Audio: sizzling, dialogue, people chatter",
        "dialogue": "老白 -> 小粉: This jianbing is the best thing I have eaten in a very long time, Jesse.",
        "scene_zh": "四合院里老白吃煎饼",
        "duration": 5,
    }, llm_client.build_ref_slots(REFS_4[:2]), rule_packs=LEGACY)),
    "enforce_rules_stall_keeps_griddle": lambda: _dump(enforce_h3_rules({
        "prompt": "Street stall with a sizzling griddle making crepe",
        "video_prompt": "Audio: sizzling griddle",
        "dialogue": "",
        "scene_zh": "胡同口的煎饼摊",
        "duration": 5,
    }, [], rule_packs=LEGACY)),
    # ---- LLM 消息拼装 ----
    "llm_storyboard_narration_no_refs": lambda: render_messages(*capture_llm(
        llm_client.generate_storyboard, FAKE_STORYBOARD,
        idea="一只猫在厨房偷吃鱼", shot_count=4, visual_style="温暖水彩绘本", rule_packs=LEGACY,
    )),
    "llm_storyboard_dialogue_en_refs": lambda: render_messages(*capture_llm(
        llm_client.generate_storyboard, FAKE_STORYBOARD,
        idea="图库在四合院吃煎饼，叮叮叔拼命按铃阻止", shot_count=2, mode="video",
        ref_images=REFS_4, dialogue_mode="dialogue_en", narration_style="黑色幽默", rule_packs=LEGACY,
    )),
    "llm_storyboard_dialogue_zh_duration": lambda: render_messages(*capture_llm(
        llm_client.generate_storyboard, FAKE_STORYBOARD,
        idea="霸总在会议室甩出合同", target_duration=60, mode="video",
        ref_images=REFS_4[:2], dialogue_mode="dialogue_zh", rule_packs=LEGACY,
    )),
    "llm_narrations": lambda: render_messages(*capture_llm(
        llm_client.generate_narrations, {"narrations": ["一", "二"]},
        title="厨房猫", prefix="watercolor", shots=[{"prompt": "cat jumps", "duration": 4},
                                                   {"prompt": "cat eats fish", "duration": 5}],
    )),
    "llm_bgm_tags": lambda: render_messages(*capture_llm(
        llm_client.suggest_bgm_tags, {"tags": "lofi, piano", "bpm": 88},
        title="厨房猫", prefix="watercolor", narrations=["小猫偷偷溜进厨房", "鱼不见了"],
    )),
    "llm_compile_shots": lambda: _render_compile("compile"),
    "llm_extract_zh": lambda: _render_compile("extract_zh"),
    # ---- 导演 Agent ----
    "agent_system_prompt": lambda: DirectorAgent(FakeAgentCtx(), llm_call=lambda *a, **k: None)
    .build_system_prompt("proj_demo", focus_shot_index=2),
    # ---- FLUX Kontext 参考生图 ----
    "kontext_prompts": lambda: "\n\n".join([
        _sanitize_kontext_scene_prompt("", 1),
        _sanitize_kontext_scene_prompt("[Character 1] wearing a hoodie with hands in pockets at a noodle stand", 1),
        _sanitize_kontext_scene_prompt("老白 hands a box to 小粉 in a courtyard, from the reference image", 2,
                                       ["老白", "小粉"]),
        _sanitize_kontext_scene_prompt("Edit the photo: put [Character 1] on a beach", 1),
    ]),
    # ---- 定妆照 ----
    "portrait_prompts": lambda: "\n\n".join(
        f"[{style} edit={edit}]\n" + "\n".join(build_portrait_prompt("二十岁的女大学生，白色连衣裙。", style, edit))
        for style in list(STYLE_PRESETS) + ["unknown_style"]
        for edit in (False, True)
    ),
}


def _render_compile(mode, packs=LEGACY):
    sent = []

    def fake_call(messages):
        sent.append({"messages": messages})
        if mode == "extract_zh":
            return {"shots": [{"uid": "s1", "scene_zh": "老白在实验室抬头"}]}
        return {"shots": [{
            "uid": "s1",
            "prompt": "Medium close-up of [Character 1] eating a crepe at a courtyard table",
            "video_prompt": "[0s-3s] [Character 1] bites. Audio: crunch, chatter",
            "dialogue": "[Character 1] -> [Character 2]: This is the best jianbing in the whole city, Jesse, trust me now.",
            "recommended_duration": 5,
        }]}

    result = llm_client.compile_shots_prompts(
        "Cinematic 35mm", REFS_4[:2],
        [{"uid": "s1", "sceneZh": "四合院里老白吃煎饼", "dialogue": "老白 -> 小粉: 这是全城最好吃的煎饼",
          "duration": 5, "motion": "zoom_in", "prompt": "old prompt", "videoPrompt": "old vp"}],
        dialogue_mode="dialogue_en", llm_call=fake_call, mode=mode, rule_packs=packs,
    )
    return render_messages(sent, result)


class PromptSnapshotTest(unittest.TestCase):
    maxDiff = None


def _make_test(name, fn):
    def test(self):
        actual = fn()
        self.assertIsInstance(actual, str)
        path = os.path.join(SNAP_DIR, f"{name}.txt")
        if UPDATE or not os.path.isfile(path):
            os.makedirs(SNAP_DIR, exist_ok=True)
            with open(path, "w", encoding="utf-8") as f:
                f.write(actual)
            if not UPDATE:
                self.fail(f"新生成快照 {os.path.relpath(path, ROOT)}，请检查内容后重新运行")
            return
        with open(path, "r", encoding="utf-8") as f:
            expected = f.read()
        self.assertEqual(expected, actual, f"提示词输出与快照 {name}.txt 不一致")
    return test


for _name, _fn in CASES.items():
    setattr(PromptSnapshotTest, f"test_{_name}", _make_test(_name, _fn))


if __name__ == "__main__":
    unittest.main()
