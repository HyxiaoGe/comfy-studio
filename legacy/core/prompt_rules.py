#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
MiniMax H3 Ref2VA 底层英文提示词的确定性净化规则。
无论提示词来自大模型编译器、导演 Agent 还是用户手改，送进 ComfyUI 前都可再过一遍：
- `Audio:` 段只保留物理环境音 / Foley（词表见 prompts/base/rules.toml [audio]）
- 执行 stage = "llm_output" 的改写规则（如规则包 hutong_jianbing 的 crepe → jianbing）
- 按对白词数 / 字数自动上调秒数，防止尾音被截断（参数见 [pacing]）
- 把 prompt 中出现的演员中文名替换为 [Character N] 占位符
"""

import math
import re

from core.prompt_lib import get_prompts

AUDIO_CLAUSE_RE = re.compile(r"(Audio\s*[:：])(.*)$", flags=re.I | re.S)

DIALOGUE_SPLIT_RE = re.compile(r"\s*(?:\||\n)+\s*")
DIALOGUE_HEAD_RE = re.compile(r"^([^:：]{1,64}?)\s*[:：]\s*(.*)$", flags=re.S)
CJK_RE = re.compile(r"[\u4e00-\u9fff]")
EN_WORD_RE = re.compile(r"[A-Za-z][A-Za-z'’-]*")


def sanitize_audio_clause(video_prompt, rule_packs=()):
    """净化 `Audio:` 段：剔除人声相关描述，删空后补兜底音效（默认 ambient room tone）。"""
    ps = get_prompts(rule_packs)
    vp = (video_prompt or "").strip()
    if not vp:
        return vp
    m = AUDIO_CLAUSE_RE.search(vp)
    if not m:
        return vp
    head = vp[: m.start()].rstrip()
    label = "Audio:"
    body = m.group(2).strip().rstrip(".")
    items = [x.strip() for x in re.split(r"\s*[,;，；]\s*", body) if x.strip()]
    forbidden = ps.regex("audio.llm_forbidden")
    kept = [it for it in items if not forbidden.search(it)]
    audio = ", ".join(kept) if kept else ps.get("audio.llm_fallback")
    sep = " " if head else ""
    return f"{head}{sep}{label} {audio}".strip()


def apply_llm_output_rules(text, scene_hint="", rule_packs=(), warnings=None):
    """执行 stage = "llm_output" 的改写规则组（基础层 + 项目启用的规则包）。"""
    return get_prompts(rule_packs).rewrite("llm_output", text or "", scene=scene_hint, warnings=warnings)


def fix_crepe(text, scene_zh=""):
    """兼容旧调用：等价于启用 hutong_jianbing 规则包执行 llm_output 规则。"""
    return apply_llm_output_rules(text, scene_zh, rule_packs=("hutong_jianbing",))


def split_dialogue_turns(dialogue):
    """`[Character 1] -> [Character 2]: text | ...` → [{"speaker","target","text"}]（speaker/target 为原始标记文本）。"""
    turns = []
    for seg in DIALOGUE_SPLIT_RE.split((dialogue or "").strip()):
        seg = seg.strip()
        if not seg:
            continue
        speaker = target = ""
        body = seg
        m = DIALOGUE_HEAD_RE.match(seg)
        if m:
            parts = re.split(r"\s*(?:->|→)\s*", m.group(1).strip(), maxsplit=1)
            speaker = parts[0].strip()
            target = parts[1].strip() if len(parts) > 1 else ""
            body = m.group(2).strip()
        turns.append({"speaker": speaker, "target": target, "text": body})
    return turns


def count_dialogue_load(dialogue):
    turns = [
        t for t in split_dialogue_turns(dialogue)
        if CJK_RE.search(t["text"]) or EN_WORD_RE.search(t["text"])
    ]
    text = " ".join(t["text"] for t in turns)
    zh = len(CJK_RE.findall(text))
    en = len(EN_WORD_RE.findall(CJK_RE.sub(" ", text)))
    speakers = {t["speaker"] for t in turns if t["speaker"]}
    return {"en_words": en, "zh_chars": zh, "turns": len(turns), "speakers": len(speakers)}


def recommend_duration(dialogue, current=5, max_sec=10):
    """
    按 prompts/base/rules.toml [pacing] 估算台词需要的秒数（默认：英文 ≤12 词 → 5s，13~15 → 6s，
    16~18 → 7s，>18 → 8s；中文按 3.4 字/秒折算；两人接话至少 6s）。结果只增不减，上限 max_sec。
    """
    pacing = get_prompts().get("pacing")
    try:
        cur = int(round(float(current or 5)))
    except (TypeError, ValueError):
        cur = 5
    load = count_dialogue_load(dialogue)
    if load["turns"] == 0 or (load["en_words"] == 0 and load["zh_chars"] == 0):
        return max(1, min(max_sec, cur))
    min_sec = int(pacing["min_sec"])
    if load["zh_chars"] > load["en_words"]:
        rec = max(min_sec, int(math.ceil(load["zh_chars"] / float(pacing["zh_chars_per_sec"]) - 1e-6)))
    else:
        w = load["en_words"]
        rec = next((int(sec) for limit, sec in pacing["en_word_steps"] if w <= limit), int(pacing["en_over_sec"]))
    if load["speakers"] >= 2 or load["turns"] >= 2:
        rec = max(rec, int(pacing["multi_turn_min_sec"]))
    return max(1, min(max_sec, max(cur, rec)))


def _slot_name_map(ref_slots):
    out = []
    for i, r in enumerate(ref_slots or []):
        if not isinstance(r, dict):
            continue
        name = str(r.get("name") or "").strip()
        slot = int(r.get("slot") or (i + 1))
        if name:
            out.append((name, slot))
    # 长名字优先，避免「老白」与「白」之类的子串误替换
    out.sort(key=lambda x: -len(x[0]))
    return out


def replace_names_with_slots(text, ref_slots):
    t = text or ""
    for name, slot in _slot_name_map(ref_slots):
        t = t.replace(name, f"[Character {slot}]")
    return t


def normalize_dialogue_tags(dialogue, ref_slots):
    """把对白说话人 / 听话人里的中文名统一为 [Character N]，并把 → 规范为 ->。"""
    turns = split_dialogue_turns(dialogue)
    if not turns:
        return (dialogue or "").strip()
    name_map = dict(_slot_name_map(ref_slots))

    def norm_tag(tok):
        tok = (tok or "").strip()
        if not tok:
            return ""
        m = re.match(r"^\[?\s*(?:Character|角色)\s*(\d+)\s*\]?$", tok, flags=re.I)
        if m:
            return f"[Character {int(m.group(1))}]"
        if tok in name_map:
            return f"[Character {name_map[tok]}]"
        return tok

    parts = []
    for t in turns:
        spk = norm_tag(t["speaker"])
        tgt = norm_tag(t["target"])
        if spk and tgt:
            parts.append(f"{spk} -> {tgt}: {t['text']}")
        elif spk:
            parts.append(f"{spk}: {t['text']}")
        else:
            parts.append(t["text"])
    return " | ".join(parts)


def enforce_h3_rules(shot, ref_slots=None, rule_packs=()):
    """对单镜英文提示词做最终确定性净化，返回新 dict（附带 warnings 列表）。rule_packs 为项目启用的规则包。"""
    s = dict(shot or {})
    scene_zh = str(s.get("scene_zh") or s.get("sceneZh") or "")
    narr = str(s.get("narration") or "")
    scene_hint = f"{scene_zh} {narr}".strip()
    warnings = []
    prompt = replace_names_with_slots(str(s.get("prompt") or ""), ref_slots)
    vprompt = replace_names_with_slots(str(s.get("video_prompt") or s.get("videoPrompt") or ""), ref_slots)
    new_prompt = apply_llm_output_rules(prompt, scene_hint, rule_packs, warnings)
    new_vprompt = apply_llm_output_rules(vprompt, scene_hint, rule_packs, warnings)
    cleaned_vp = sanitize_audio_clause(new_vprompt, rule_packs)
    if cleaned_vp != new_vprompt:
        warnings.append("已从 Audio 段剔除人声描述")
    dialogue = normalize_dialogue_tags(str(s.get("dialogue") or ""), ref_slots)
    cur = s.get("duration") or 5
    dur = recommend_duration(dialogue, cur)
    try:
        if dur > int(round(float(cur))):
            warnings.append(f"台词较长，秒数已从 {cur}s 自动调到 {dur}s")
    except (TypeError, ValueError):
        pass
    s.update({"prompt": new_prompt, "video_prompt": cleaned_vp, "dialogue": dialogue, "duration": dur})
    s["warnings"] = warnings
    return s
