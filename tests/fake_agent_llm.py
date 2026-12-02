# -*- coding: utf-8 -*-
"""
冒烟测试专用的假 LLM 桩：server.py 仅在设置了 AGENT_FAKE_LLM=tests.fake_agent_llm 时加载。
- compile_llm(messages)：模拟提示词编译器，故意输出违反铁律的内容以验证确定性净化器兜底
- agent_llm(messages, tools)：模拟 OpenAI tool-calling，按用户原话关键词决定调用哪些工具
"""

import json
import re


def _briefs_from(messages):
    user = messages[-1]["content"]
    start = user.find("[", user.find("需要编译的镜头") if "需要编译的镜头" in user else user.find("镜头："))
    return json.loads(user[start:])


def compile_llm(messages):
    briefs = _briefs_from(messages)
    if "scene_zh" in messages[0]["content"] and "改写为" in messages[0]["content"]:
        return {"shots": [{"uid": b["uid"], "scene_zh": f"（提取）{b['old_prompt'][:20]}"} for b in briefs]}
    out = []
    for b in briefs:
        out.append({
            "uid": b["uid"],
            "prompt": f"Medium shot, [Character 1] lifts a steaming crepe beside a courtyard table ({b['scene_zh'][:10]})",
            "video_prompt": "[0s-3s] [Character 1] bites; [Character 4] slams the brass bell. "
                            "Audio: crisp metallic brass desk bell ringing, distant chatter, no speech",
            "dialogue": b["dialogue"] or "[Character 3] -> [Character 4]: What is it Tio?",
            "recommended_duration": 5,
        })
    return {"shots": out}


def _last_user_text(messages):
    for m in reversed(messages):
        if m.get("role") == "user":
            return m.get("content") or ""
    return ""


def _focus_index(messages):
    text = _last_user_text(messages)
    m = re.search(r"第 #(\d+) 镜", text)
    return int(m.group(1)) if m else 1


def agent_llm(messages, tools):  # noqa: ARG001
    """返回 OpenAI 风格的 assistant message dict。"""
    user = _last_user_text(messages)
    tool_msgs = [m for m in messages if m.get("role") == "tool"]
    if tool_msgs:
        return {"role": "assistant", "content": "好的，已按你的意见处理完毕。"}
    calls = []
    if "加到6秒" in user or "改成6秒" in user:
        calls.append(("revise_shots", {"updates": [{"shot_index": _focus_index(messages), "duration": 6,
                                                    "scene_zh": "老白拍了一下桌子"}]}))
    if "铃" in user:
        calls.append(("mix_shot_sfx", {"shot_index": _focus_index(messages), "sfx_id": "sfx_brass_bell"}))
    if "全片重拍" in user or "全部重拍" in user:
        calls.append(("render_shots", {"shot_indices": [1, 2, 3, 4, 5, 6], "target_gpu": "current"}))
    if "开4090" in user or "开 4090" in user:
        calls.append(("render_shots", {"shot_indices": [1], "target_gpu": "autodl"}))
    if "重拍这镜" in user:
        calls.append(("render_shots", {"shot_indices": [_focus_index(messages)]}))
    if not calls:
        return {"role": "assistant", "content": "收到。"}
    return {
        "role": "assistant",
        "content": "",
        "tool_calls": [
            {"id": f"call_{i}", "type": "function",
             "function": {"name": n, "arguments": json.dumps(a, ensure_ascii=False)}}
            for i, (n, a) in enumerate(calls)
        ],
    }
