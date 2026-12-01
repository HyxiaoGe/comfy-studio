#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
ComfyUI 批量分镜出片流水线 —— MiniMax H3 + FFmpeg 无损拼接
用法：
    python -m core.video_runner --shots presets/kitchen_cat_shots.json
"""

import argparse
import copy
import math
import os
import random
import re
import subprocess
import sys
import uuid

from core.comfy_client import (
    DEFAULT_SERVER,
    download_outputs,
    ensure_api_workflow,
    list_workflow_nodes,
    load_json,
    queue_prompt,
    text_key,
    text_nodes,
    wait_history,
)
from core.image_runner import map_ref_character_tokens

DEFAULT_TIMEOUT = 1800
POLL_INTERVAL = 10

VIDEO_CAMERA_CUES = {
    "zoom_in": "smooth slow camera push-in",
    "zoom_out": "smooth slow camera pull-out",
    "pan_left": "smooth gentle camera pan left",
    "pan_right": "smooth gentle camera pan right",
    "static": "steady locked-off tripod shot",
}

H3_CAMERA_SENTENCES = {
    "zoom_in": "The camera pushes in with small amplitude at slow speed.",
    "zoom_out": "The camera pulls out with small amplitude at slow speed.",
    "pan_left": "The camera pans left with small amplitude at slow speed.",
    "pan_right": "The camera pans right with small amplitude at slow speed.",
    "static": "The camera holds a static shot.",
}


def _strip_stiff_phrases(text):
    out = (text or "").strip()
    if not out:
        return ""
    out = re.sub(
        r"\bwith\s+(?:both\s+)?(?:their\s+|his\s+|her\s+)?hands?\s+in\s+(?:their\s+|his\s+|her\s+)?pockets?\b",
        "with relaxed natural hand gestures",
        out,
        flags=re.I,
    )
    out = re.sub(
        r"\bboth\s+men\s+",
        "the first man leads the gesture while the second man reacts naturally and ",
        out,
        flags=re.I,
    )
    out = re.sub(r"\s+,", ",", out)
    out = re.sub(r"\s{2,}", " ", out).strip(" ,.")
    return out


def _clean_style_sentence(prefix_text):
    raw = (prefix_text or "").strip()
    if not raw:
        return "The target video uses a realistic live-action 35mm film style with natural warm lighting, shallow depth of field, and authentic skin texture."
    cleaned = re.sub(
        r",?\s*\bno\s+(?:text|watermark|watermarks|subtitles|logos|signature|letters)\b",
        "",
        raw,
        flags=re.I,
    )
    cleaned = re.sub(r"\s+,", ",", cleaned)
    cleaned = re.sub(r",\s*,+", ", ", cleaned)
    cleaned = re.sub(r"\s{2,}", " ", cleaned).strip(" ,.")
    if not cleaned:
        return "The target video uses a realistic live-action 35mm film style with natural warm lighting and shallow depth of field."
    if re.match(r"^the\s+target\s+video\b", cleaned, flags=re.I):
        return cleaned if cleaned.endswith(".") else f"{cleaned}."
    return f"The target video uses a {cleaned[0].lower() + cleaned[1:] if len(cleaned) > 1 else cleaned.lower()}."


def _extract_or_default_audio_cue(action_text, scene_text, has_dialogue=False):
    raw_cue = ""
    cleaned_action = action_text or ""
    for src in (action_text, scene_text):
        if not src:
            continue
        m = re.search(r"\bAudio\s*:\s*([^\n]+)", src, flags=re.I)
        if m:
            raw_cue = m.group(1).strip(" ,.")
            cleaned_action = re.sub(r"\bAudio\s*:\s*[^\n]+", "", cleaned_action, flags=re.I).strip(" ,.;")
            break

    if raw_cue:
        # 剔除可能误导 H3 overall_soundscape 通道的否定词或对白词（H3 官方规范禁止在 overall_soundscape 提对白或配乐）
        cue = re.sub(
            r",?\s*\bno\s+(?:background\s+)?(?:spoken\s+)?(?:speech|dialogue|voiceover|music|score|vocals)\b",
            "",
            raw_cue,
            flags=re.I,
        )
        # 剔除“人声类”环境音（chatter / murmur / conversation 等）：H3 会把它们渲染成含糊不清的人声，
        # 台词只允许来自 <d>...</d>；无台词镜头更不应出现任何可辨/不可辨的人声
        parts_cue = [x.strip() for x in cue.split(",")]
        parts_cue = [
            x for x in parts_cue
            if x and not re.search(
                r"\b(?:chatter|chatting|murmur\w*|mutter\w*|babbl\w*|whisper\w*|conversations?|voices?|"
                r"crowd\s+(?:talk|noise|chat)\w*|people\s+(?:talk|chat)\w*|talking|shouting|yelling|hawking|vendor\s+calls?|"
                r"speech|dialogue|singing|humming)\b",
                x,
                flags=re.I,
            )
        ]
        cue = ", ".join(parts_cue)
        cue = re.sub(r"\s+,", ",", cue)
        cue = re.sub(r",\s*,+", ", ", cue)
        cue = re.sub(r"\s{2,}", " ", cue).strip(" ,.")
        if cue:
            if not re.search(r"\b(?:continues?|echoes?|fills?|sounds?|audible|throughout)\b", cue, flags=re.I):
                sentence = f"Natural environmental sounds of {cue} continue gently throughout the scene."
            else:
                sentence = cue[0].upper() + cue[1:]
                if not sentence.endswith("."):
                    sentence += "."
            return cleaned_action, sentence

    return (
        cleaned_action,
        "Realistic environmental ambience and subtle physical foley matching the movement in the scene continue gently throughout the video.",
    )


def _normalize_spoken_punctuation(text, is_cjk=False):
    s = re.sub(r"\s{2,}", " ", (text or "").strip()).strip('"“”\'')
    if not s:
        return ""
    if is_cjk:
        if s[-1] not in ("。", "！", "？", ".", "!", "?"):
            s += "。"
    else:
        if s[-1] not in (".", "!", "?"):
            s += "."
    return s


def plan_h3_shot_dialogue(
    dialogue_text,
    dialogue_lang="",
    ref_labels=None,
    ref_count=0,
    char_audio_map=None,
    audio_slot_map=None,
):
    """
    按照 MiniMax-H3 官方 `ref-en.txt` / `base-en.txt` 规范解析本镜角色台词：
    - 按本镜实际开口先后顺序分配全局说话人 ID: (S1), (S2)...
    - 仅提取本镜实际开口角色所绑定的参考音频列表 `shot_audio_filenames`（顺序与 <Audio 1>, <Audio 2> 严格一致，杜绝悬空音频槽位）
    - 生成 `<d>[English] ...</d>` 或 `<d>[Chinese] ...</d>` 标准口型标记
    """
    raw = (dialogue_text or "").strip()
    labels = [str(x or "").strip() for x in (ref_labels or [])]
    max_char = max(int(ref_count or 0), len(labels), 1)
    c_audio_map = dict(char_audio_map or {})
    legacy_slot_map = dict(audio_slot_map or {})

    empty_plan = {
        "has_spoken": False,
        "turns": [],
        "speaker_map": {},
        "char_to_audio_num": {},
        "shot_audio_filenames": [],
    }
    if not raw:
        return empty_plan

    def _match_char_slot(tok):
        clean_tok = (tok or "").strip()
        if not clean_tok:
            return None
        m_num = re.match(
            r"^(?:\[\s*(?:Character|Role|Image|Picture|Subject)\s*(\d+)\s*\]|<\s*(?:Picture|Image|Character|Subject)\s*(\d+)\s*>|(?:Character|Subject|角色|人物)\s*(\d+))$",
            clean_tok,
            flags=re.I,
        )
        if m_num:
            num = int(m_num.group(1) or m_num.group(2) or m_num.group(3) or 1)
            return max(0, min(max_char - 1, num - 1))
        for idx, cname in enumerate(labels):
            if cname and clean_tok.lower() == cname.lower():
                return idx
        return None

    segments = [seg.strip() for seg in re.split(r"\s*(?:\||\n)+\s*", raw) if seg.strip()]
    raw_turns = []
    for seg in segments:
        speaker_idx = 0
        target_char_num = None
        line_body = seg

        m_head = re.match(r"^([^:：]{1,64}?)\s*[:：]\s*(.+)$", seg, flags=re.S)
        if m_head:
            head_part = m_head.group(1).strip()
            arrow_parts = re.split(r"\s*(?:->|→)\s*", head_part, maxsplit=1)
            spk_slot = _match_char_slot(arrow_parts[0])
            if spk_slot is not None:
                speaker_idx = spk_slot
                line_body = m_head.group(2).strip()
                if len(arrow_parts) > 1:
                    tgt_slot = _match_char_slot(arrow_parts[1])
                    if tgt_slot is not None and tgt_slot != speaker_idx:
                        target_char_num = tgt_slot + 1

        line_body = re.sub(
            r"^<d>\s*(?:\[\s*[a-zA-Z]+\s*\]|lang\s*:\s*[a-zA-Z]+\s*)?",
            "",
            line_body,
            flags=re.I,
        )
        line_body = re.sub(r"</d>$", "", line_body, flags=re.I).strip()
        has_cjk = bool(re.search(r"[\u4e00-\u9fff]", line_body))
        is_zh = has_cjk or str(dialogue_lang).strip().lower() in ("zh", "cn", "chinese")
        clean_line = _normalize_spoken_punctuation(line_body, is_cjk=is_zh)
        if not clean_line:
            continue

        raw_turns.append({
            "char_num": speaker_idx + 1,
            "target_char_num": target_char_num,
            "lang_name": "Chinese" if is_zh else "English",
            "line": clean_line,
        })

    if not raw_turns:
        return empty_plan

    # 按本镜实际发声顺序分配 (S1), (S2) 及紧凑的 <Audio 1>, <Audio 2>（最多 3 路参考音）
    speaker_map = {}
    char_to_audio_num = {}
    shot_audio_filenames = []

    for t in raw_turns:
        cnum = t["char_num"]
        if cnum not in speaker_map:
            speaker_map[cnum] = f"S{len(speaker_map) + 1}"
            if cnum in c_audio_map and c_audio_map[cnum] and len(shot_audio_filenames) < 3:
                shot_audio_filenames.append(c_audio_map[cnum])
                char_to_audio_num[cnum] = len(shot_audio_filenames)
            elif cnum in legacy_slot_map and cnum not in char_to_audio_num:
                char_to_audio_num[cnum] = int(legacy_slot_map[cnum])

    turns = []
    for t in raw_turns:
        cnum = t["char_num"]
        turns.append({
            "char_num": cnum,
            "target_char_num": t.get("target_char_num"),
            "speaker_id": speaker_map[cnum],
            "audio_num": char_to_audio_num.get(cnum),
            "lang_name": t["lang_name"],
            "line": t["line"],
        })

    return {
        "has_spoken": True,
        "turns": turns,
        "speaker_map": speaker_map,
        "char_to_audio_num": char_to_audio_num,
        "shot_audio_filenames": shot_audio_filenames,
    }


def _join_tag_list(items):
    seq = [x for x in (items or []) if x]
    if not seq:
        return ""
    if len(seq) == 1:
        return seq[0]
    if len(seq) == 2:
        return f"{seq[0]} and {seq[1]}"
    return f"{', '.join(seq[:-1])}, and {seq[-1]}"


def select_shot_active_refs(
    clean_refs,
    ref_labels=None,
    char_audio_map=None,
    prompt="",
    video_prompt="",
    dialogue="",
):
    """
    按单镜实际出场角色裁剪参考图与参考音（例如项目绑了 3 名角色，但特写镜仅出现 [Character 3]/图库 时，
    仅向 H3 注入图库 1 张参考图并将其重映射为本镜的 [Character 1]，防止无关角色被硬塞进特写画面）。
    若文本未显式点名任何角色，则保留全量参考图以兼容泛化提示词。
    """
    refs = list(clean_refs or [])
    total = len(refs)
    labels = [str(x or "").strip() for x in (ref_labels or [])]
    while len(labels) < total:
        labels.append(f"角色{len(labels) + 1}")
    aud_map = dict(char_audio_map or {})

    if total <= 1:
        return refs, labels[:total], aud_map, prompt or "", video_prompt or "", dialogue or ""

    combined = f"{prompt or ''}\n{video_prompt or ''}\n{dialogue or ''}"
    active_globals = []
    slot_patterns = {}

    for idx in range(total):
        g_num = idx + 1
        pats = [
            rf"\[\s*(?:Character|Role|Image|Picture|Subject)\s*{g_num}\s*\]",
            rf"<\s*(?:Picture|Image|Character|Subject)\s*{g_num}\s*>",
            rf"\b(?:Reference\s+Image|Character|Subject)\s*{g_num}\b",
            rf"(?:角色|人物|参考图)\s*{g_num}",
        ]
        cname = labels[idx]
        if cname and not re.match(r"^(?:角色|人物|参考图|role|char|character)\s*\d+$", cname, re.I):
            esc = re.escape(cname)
            pats.append(esc if re.search(r"[\u4e00-\u9fff]", cname) else rf"\b{esc}\b")
        slot_patterns[g_num] = pats
        if any(re.search(p, combined, flags=re.I) for p in pats):
            active_globals.append(g_num)

    if not active_globals or len(active_globals) == total:
        return refs, labels[:total], aud_map, prompt or "", video_prompt or "", dialogue or ""

    g_to_local = {g_num: l_idx + 1 for l_idx, g_num in enumerate(active_globals)}

    def _remap_text(txt):
        s = txt or ""
        if not s:
            return ""
        for g_num, l_num in g_to_local.items():
            sentinel = f"__H3_ACTIVE_CHAR_{l_num}__"
            for pat in slot_patterns[g_num]:
                s = re.sub(pat, sentinel, s, flags=re.I)
        for l_num in range(1, len(active_globals) + 1):
            s = s.replace(f"__H3_ACTIVE_CHAR_{l_num}__", f"[Character {l_num}]")
        return s

    sub_refs = [refs[g - 1] for g in active_globals]
    sub_labels = [labels[g - 1] for g in active_globals]
    sub_aud_map = {
        l_idx + 1: aud_map[g]
        for l_idx, g in enumerate(active_globals)
        if g in aud_map and aud_map[g]
    }
    return (
        sub_refs,
        sub_labels,
        sub_aud_map,
        _remap_text(prompt),
        _remap_text(video_prompt),
        _remap_text(dialogue),
    )


STATIONARY_PROP_RE = re.compile(
    r"\b(?:stall|cart|griddle|vendor|counter|table|stove|pan|wok|crepe|desk|bench|window|booth|stand|shop)\b",
    flags=re.I,
)
STALL_GRIDDLE_RE = re.compile(
    r"\b(?:stall|cart|griddle|vendor|stove|pan|wok|crepe)\b",
    flags=re.I,
)


def _upgrade_framing_for_speech(scene_text, ref_count=1):
    """开口说台词的镜头：升级远景/纯背影为斜侧近中景，且在摊位/台面等固定交互物前自动驻足围观，防止边说边走过头把摊位甩出画面。"""
    s = (scene_text or "").strip().strip(" ,.")
    if not s:
        if ref_count >= 3:
            subj_str = _join_tag_list([f"<Subject {i + 1}>" for i in range(ref_count)])
            return f"A medium waist-up group shot captured from a three-quarter angle frames {subj_str} conversing naturally within the scene"
        if ref_count == 2:
            return "A medium waist-up two-shot captured from a three-quarter side angle frames <Subject 1> and <Subject 2> standing and conversing naturally within the scene"
        return "A medium chest-up shot captured from a three-quarter side angle frames <Subject 1> standing engaged naturally in the scene"

    target_framing = (
        "Medium waist-up group shot"
        if ref_count >= 3
        else ("Medium waist-up two-shot" if ref_count == 2 else "Medium chest-up shot")
    )
    s = re.sub(
        r"^(?:extreme\s+wide|wide|long|full|establishing)\s+shot(?:\s+from\s+behind)?\b",
        target_framing,
        s,
        flags=re.I,
    )
    s = re.sub(r"\bfrom\s+behind(?!\s+the\b)\b", "captured from a three-quarter side angle", s, flags=re.I)
    s = re.sub(r"\bwalking\s+away\b", "standing stationary and conversing", s, flags=re.I)
    if STATIONARY_PROP_RE.search(s):
        s = re.sub(
            r"\b(?:stepping\s+forward|walking\s+(?:forward|slowly|toward|along|down|past)|strolling(?:\s+past)?)\b",
            "standing stationary right beside the stall",
            s,
            flags=re.I,
        )
    # 软化首帧静图描述里的静态伸手指指点点（pointing at）与鼓腮咀嚼（mid-chew），避免影响开口对白表现
    s = re.sub(r"\bpointing\s+at\b", "looking attentively at", s, flags=re.I)
    s = re.sub(r"\bmid-chew\b", "smiling warmly", s, flags=re.I)
    s = re.sub(r"\bsilhouetted\b", "warmly lit on their faces", s, flags=re.I)
    s = re.sub(
        r",?\s*\bno\s+(?:text|watermark|watermarks|subtitles|logos)\b",
        "",
        s,
        flags=re.I,
    ).strip(" ,.")
    return s


def _strip_timeline_tags(action_text):
    if not action_text:
        return ""
    s = re.sub(r"\[\s*\d+(?:\.\d+)?s\s*[-–]\s*\d+(?:\.\d+)?s\s*\]\s*", "", action_text, flags=re.I)
    s = re.sub(r"\s*;\s*", ", then ", s)
    s = re.sub(r"\s{2,}", " ", s).strip(" ,.")
    return s


def build_video_prompt(
    base_prompt,
    video_prompt="",
    motion="",
    prefix="",
    has_first_frame=False,
    target_engine="local_i2v",
    ref_labels=None,
    ref_count=0,
    duration=5.0,
    dialogue="",
    dialogue_lang="",
    audio_slot_map=None,
    char_audio_map=None,
):
    """
    构造适配不同视频后端的高自然度动态与原声口型同步提示词：
    - local_r2v: MiniMax H3 Ref2VA 官方六段式规范（subject_definitions / summary / retention_analysis / detailed_description / overall_soundscape / non_diegetic_music）
    - local_i2v / local_t2v: MiniMax H3 Base 官方三段式规范（integrated_multimodal_description / overall_soundscape / non_diegetic_music）
    - bailian_r2v: 百炼万相 R2V（character1 / character2 槽位绑定）
    - bailian_i2v / bailian_t2v: 百炼万相 I2V/T2V（强化主体微动作与自然肢体交互）
    """
    raw_action = _strip_stiff_phrases(video_prompt)
    raw_base = _strip_stiff_phrases(base_prompt)
    clean_prefix = (prefix or "").strip().strip(" ,.")
    motion_key = (motion or "").strip().lower()
    camera_cue = VIDEO_CAMERA_CUES.get(motion_key, "steady natural handheld camera")
    h3_cam_sentence = H3_CAMERA_SENTENCES.get(
        motion_key, "The camera moves with subtle handheld breathing motion at slow speed."
    )
    has_dlg_input = bool((dialogue or "").strip())

    # 1. 百炼万相 R2V（character1 / character2 官方标识语法）
    if target_engine == "bailian_r2v":
        core = raw_action or raw_base or "character1 interacts naturally in the scene"
        mapped = map_ref_character_tokens(core, ref_labels=ref_labels, target="bailian_r2v")
        if ref_count >= 2 and "character1" not in mapped.lower() and "character2" not in mapped.lower():
            mapped = f"character1 on the left and character2 beside them: {mapped}"
        elif ref_count == 1 and "character1" not in mapped.lower():
            mapped = f"character1: {mapped}"
        style_head = f"{clean_prefix}. " if clean_prefix and ref_count == 0 else ""
        return f"{style_head}{mapped}, natural staggered human motion and expressive reactions, {camera_cue}"

    # 2. 本地 MiniMax H3 Ref2VA（严格遵循官方 skills/h3-prompt-writing/references/ref-en.txt 六段式结构）
    if target_engine == "local_r2v":
        eff_ref_count = max(1, int(ref_count or len(ref_labels or []) or 1))
        dlg_plan = plan_h3_shot_dialogue(
            dialogue,
            dialogue_lang=dialogue_lang,
            ref_labels=ref_labels,
            ref_count=eff_ref_count,
            char_audio_map=char_audio_map,
            audio_slot_map=audio_slot_map,
        )
        has_spoken = dlg_plan["has_spoken"]
        turns = dlg_plan["turns"]
        speaker_map = dlg_plan["speaker_map"]
        char_to_audio_num = dlg_plan["char_to_audio_num"]

        act_no_aud, soundscape_sentence = _extract_or_default_audio_cue(
            raw_action, raw_base, has_dialogue=has_spoken
        )
        soundscape_sentence = map_ref_character_tokens(
            soundscape_sentence, ref_labels=ref_labels, target="plain"
        )
        scene_subj = map_ref_character_tokens(raw_base, ref_labels=ref_labels, target="h3_subject")
        act_subj = map_ref_character_tokens(
            _strip_timeline_tags(act_no_aud), ref_labels=ref_labels, target="h3_subject"
        )

        # Section 1: subject_definitions
        subj_lines = []
        for idx in range(eff_ref_count):
            snum = idx + 1
            subj_lines.append(
                f"<Subject {snum}> is the person in <Picture {snum}>, preserving their exact facial structure, age, hair, headwear or glasses, and outfit."
            )
        audio_pairs = sorted(char_to_audio_num.items(), key=lambda kv: kv[1])
        for cnum, anum in audio_pairs:
            spk_id = speaker_map.get(cnum, f"S{anum}")
            first_lang = next(
                (t["lang_name"] for t in turns if t["char_num"] == cnum),
                "Chinese" if str(dialogue_lang).lower() == "zh" else "English",
            )
            subj_lines.append(
                f"<Audio {anum}> is the voice-timbre reference for <Subject {cnum}> ({spk_id}), containing a spoken {first_lang} vocal layer."
            )

        # Section 2: summary
        subj_list_str = _join_tag_list([f"<Subject {i + 1}>" for i in range(eff_ref_count)])
        if audio_pairs:
            aud_list_str = _join_tag_list([f"<Audio {anum}>" for _, anum in audio_pairs])
            summary_line = (
                f"[reference generation + audio reference] The target video shows {subj_list_str} interacting in a live-action scene, "
                f"using {aud_list_str} as the vocal timbre reference for synchronized on-screen lip-synced dialogue."
            )
        else:
            summary_line = (
                f"[reference generation] The target video shows {subj_list_str} interacting naturally in a live-action scene with realistic environmental sound."
            )

        # Section 3: retention_analysis（注意官方规范：retention_analysis 严禁出现 (S1)/(S2)）
        ret_lines = []
        for idx in range(eff_ref_count):
            snum = idx + 1
            ret_lines.append(
                f"<Subject {snum}> (appears in [Shot 1]): fully_preserved - exact facial identity, head proportions, and clothing from <Picture {snum}> are retained without blending."
            )
        for cnum, anum in audio_pairs:
            ret_lines.append(
                f"<Audio {anum}>: reference - its vocal timbre, pitch, and delivery cadence guide the on-screen dialogue of <Subject {cnum}> without copying the original signal."
            )

        # Section 4: detailed_description
        style_sentence = _clean_style_sentence(clean_prefix)
        if has_spoken:
            framed_scene = _upgrade_framing_for_speech(scene_subj, ref_count=eff_ref_count)
            if not re.search(r"<subject\s+\d+>", framed_scene, flags=re.I):
                if eff_ref_count >= 3:
                    framed_scene = f"Medium waist-up group shot of {subj_list_str} with clear facial visibility, {framed_scene}"
                elif eff_ref_count == 2:
                    framed_scene = f"Medium waist-up two-shot of <Subject 1> on the left and <Subject 2> on the right with clear facial visibility, {framed_scene}"
                else:
                    framed_scene = f"Medium chest-up shot of <Subject 1> with clear facial visibility, {framed_scene}"

            has_stationary_prop = bool(STATIONARY_PROP_RE.search(framed_scene))
            is_stall_griddle = bool(STALL_GRIDDLE_RE.search(framed_scene))
            if has_stationary_prop:
                prop_label = "the stall" if is_stall_griddle else "the table"
                subj_ref_word = "the character" if eff_ref_count == 1 else "the characters"
                eff_cam_sentence = (
                    f"The camera holds a steady framing keeping {subj_ref_word} and {prop_label} clearly in view, with a subtle slow push-in."
                    if motion_key in ("pan_left", "pan_right", "zoom_in")
                    else h3_cam_sentence
                )
                if is_stall_griddle:
                    anchor_clause = (
                        " The character remains standing right beside the stall throughout the entire shot without walking past it, keeping the sizzling griddle clearly visible in the foreground."
                        if eff_ref_count == 1
                        else " They remain standing right beside the stall throughout the entire shot without walking past it, keeping the sizzling griddle clearly visible in the foreground."
                    )
                else:
                    anchor_clause = (
                        " The character remains at the table throughout the entire shot without drifting out of frame."
                        if eff_ref_count == 1
                        else " They remain in position around the table throughout the entire shot without drifting out of frame."
                    )
            else:
                eff_cam_sentence = h3_cam_sentence
                anchor_clause = ""

            spoken_sentences = []
            spoken_char_nums = {t["char_num"] for t in turns}
            for t_idx, t in enumerate(turns):
                cnum = t["char_num"]
                spk_id = t["speaker_id"]
                anum = t["audio_num"]
                lang_name = t["lang_name"]
                line_txt = t["line"]
                others = [n for n in range(1, eff_ref_count + 1) if n != cnum]
                partner_num = t.get("target_char_num")
                if not partner_num or partner_num == cnum or partner_num > eff_ref_count:
                    partner_num = None
                    if t_idx > 0 and turns[t_idx - 1]["char_num"] != cnum:
                        partner_num = turns[t_idx - 1]["char_num"]
                    elif t_idx + 1 < len(turns) and turns[t_idx + 1]["char_num"] != cnum:
                        partner_num = turns[t_idx + 1]["char_num"]
                    elif others:
                        partner_num = others[0]
                primary_other = f"<Subject {partner_num}>" if partner_num else ""
                others_str = _join_tag_list([f"<Subject {n}>" for n in others])
                is_exclaim = "!" in line_txt or "！" in line_txt

                lead_word = "At the start of the shot," if t_idx == 0 else "Immediately afterward,"
                if primary_other:
                    if is_stall_griddle:
                        gaze_dir = (
                            f"leans slightly toward the sizzling griddle watching the food being made and glances at {primary_other} without looking into the camera lens"
                            if t_idx == 0
                            else f"looks down at the steaming food on the stall and turns excitedly toward {primary_other} without looking into the camera lens"
                        )
                    else:
                        gaze_dir = (
                            f"watches the scene in front of them and glances naturally toward {primary_other} without looking into the camera lens"
                            if t_idx == 0
                            else f"turns naturally toward {primary_other} without looking into the camera lens"
                        )
                else:
                    gaze_dir = "keeps a natural in-world eye-line on the scene in front of them without looking into the camera lens"
                voice_ref_phrase = (
                    f"in the exact vocal timbre and cadence referenced from <Audio {anum}>"
                    if anum
                    else "in a clear natural conversational voice"
                )
                if others:
                    passive_others = [
                        n for n in others if f"<subject {n}>" not in (act_subj or "").lower()
                    ]
                    if t_idx == 0:
                        gesture_desc = (
                            "gestures animatedly with one hand and intense facial energy"
                            if is_exclaim
                            else "tilts their head slightly with a restrained open-palm gesture"
                        )
                        if passive_others:
                            p_str = _join_tag_list([f"<Subject {n}>" for n in passive_others])
                            watch_verb = "remains" if len(passive_others) == 1 else "remain"
                            body_cue = (
                                f"{gesture_desc} while {p_str} {watch_verb} relaxed with hands down watching quietly (never pointing simultaneously)"
                            )
                        else:
                            body_cue = gesture_desc
                    else:
                        body_cue = "nods naturally with composed, un-mirrored body language"
                else:
                    if act_subj:
                        body_cue = act_subj.rstrip(" .")
                    elif is_exclaim:
                        body_cue = "leans forward with wide intense eyes and explosive animated energy"
                    else:
                        body_cue = "shifts posture subtly with relaxed natural body language"
                spoken_sentences.append(
                    f"{lead_word} <Subject {cnum}> ({spk_id}) {gaze_dir}, {body_cue}, opens their mouth with clear, expressive lip articulation, and says {voice_ref_phrase}: <d>[{lang_name}] {line_txt}</d> <Subject {cnum}> then closes their lips naturally."
                )

            silent_nums = [n for n in range(1, eff_ref_count + 1) if n not in spoken_char_nums]
            if silent_nums:
                silent_str = _join_tag_list([f"<Subject {n}>" for n in silent_nums])
                keep_v = "keeps" if len(silent_nums) == 1 else "keep"
                spoken_sentences.append(
                    f"Meanwhile, {silent_str} {keep_v} their lips closed without speaking any words."
                )

            extra_action = (
                f" {act_subj.rstrip(' .')}."
                if (act_subj and eff_ref_count >= 2)
                else ""
            )
            shot_one = (
                f"[Shot 1] {framed_scene}.{anchor_clause} {eff_cam_sentence}{extra_action} "
                f"{' '.join(spoken_sentences)}"
            )
        else:
            base_scene = re.sub(
                r"\b(?:chatting|talking|conversing|speaking|gossiping)\b",
                "interacting",
                scene_subj,
                flags=re.I,
            )
            if not re.search(r"<subject\s+\d+>", f"{base_scene} {act_subj}", flags=re.I):
                if eff_ref_count >= 2:
                    base_scene = f"{subj_list_str}: {base_scene}" if base_scene else f"{subj_list_str} interact naturally in the scene"
                else:
                    base_scene = f"<Subject 1>: {base_scene}" if base_scene else "<Subject 1> moves naturally in the scene"
            act_subj = re.sub(
                r"\b(?:chatting|talking|conversing|speaking|gossiping)\b", "interacting", act_subj, flags=re.I
            )
            motion_body = (
                f" {act_subj}."
                if act_subj
                else " The characters shift posture naturally with asynchronous hand gestures, blinking, and lifelike facial expressions."
            )
            # 无台词镜头：明确不说话，避免模型对“边走边比划”的镜头自行生成含糊人声；允许进食动作
            who = (
                "All characters stay"
                if eff_ref_count >= 3
                else ("Both characters stay" if eff_ref_count == 2 else "The character stays")
            )
            motion_body += (
                f" {who} silent throughout: no one speaks, and mouths move only for eating, breathing,"
                " or natural expressions, communicating through gestures, glances, and facial expressions."
            )
            shot_one = f"[Shot 1] {base_scene}. {h3_cam_sentence}{motion_body}"

        return (
            "subject_definitions:\n"
            + "\n".join(subj_lines)
            + "\n\nsummary:\n"
            + summary_line
            + "\n\nretention_analysis:\n"
            + "\n".join(ret_lines)
            + "\n\ndetailed_description:\n"
            + f"{style_sentence}\n{shot_one}"
            + "\n\noverall_soundscape:\n"
            + soundscape_sentence
            + "\n\nnon_diegetic_music:\nN/A"
        )

    # 3. 百炼万相 I2V / T2V
    if target_engine in ("bailian_i2v", "bailian_t2v"):
        act_no_aud, _ = _extract_or_default_audio_cue(raw_action, raw_base, has_dialogue=has_dlg_input)
        plain_act = map_ref_character_tokens(act_no_aud, ref_labels=ref_labels, target="plain")
        plain_base = map_ref_character_tokens(raw_base, ref_labels=ref_labels, target="plain")
        if has_first_frame:
            if plain_act:
                return f"{plain_act}, natural staggered body language, expressive facial micro-reactions and lively background activity, {camera_cue}"
            lively = re.sub(
                r"\bstanding\b",
                "shifting weight naturally and gesturing while talking" if has_dlg_input else "shifting weight naturally and gesturing",
                plain_base,
                flags=re.I,
            )
            return (
                "Natural lifelike motion: the characters turn their heads, gesture asymmetrically with their hands, "
                f"blink and exchange natural expressions while background people and elements move organically. {lively}, {camera_cue}"
            )
        core = plain_act or plain_base or "cinematic natural character movement"
        parts = [p for p in (clean_prefix, core, camera_cue) if p]
        return ", ".join(parts)

    # 4. 本地 MiniMax H3 Base（首帧图生视频 I2VA / 纯文生视频 T2VA，遵循官方 base-en.txt 三段式结构）
    dlg_plan = plan_h3_shot_dialogue(
        dialogue,
        dialogue_lang=dialogue_lang,
        ref_labels=ref_labels,
        ref_count=ref_count,
    )
    act_no_aud, soundscape_sentence = _extract_or_default_audio_cue(
        raw_action, raw_base, has_dialogue=dlg_plan["has_spoken"]
    )
    plain_act = _strip_timeline_tags(
        map_ref_character_tokens(act_no_aud, ref_labels=ref_labels, target="plain")
    )
    plain_base = map_ref_character_tokens(raw_base, ref_labels=ref_labels, target="plain")
    if not dlg_plan["has_spoken"]:
        # 无台词镜头避免“聊天/说话”类动词诱发模型自行生成含糊人声
        plain_act = re.sub(r"\b(?:chatting|talking|conversing|speaking|gossiping)\b", "interacting", plain_act, flags=re.I)
        plain_base = re.sub(r"\b(?:chatting|talking|conversing|speaking|gossiping)\b", "interacting", plain_base, flags=re.I)

    dlg_inline = ""
    if dlg_plan["has_spoken"]:
        parts = []
        for t in dlg_plan["turns"]:
            ord_label = "first character" if t["char_num"] == 1 else "second character"
            parts.append(
                f"The {ord_label} ({t['speaker_id']}) opens their mouth clearly and says: <d>[{t['lang_name']}] {t['line']}</d>"
            )
        dlg_inline = " " + " ".join(parts)

    if has_first_frame:
        lively_base = re.sub(
            r"\bstanding\b",
            "conversing with relaxed posture" if dlg_plan["has_spoken"] else "standing with relaxed posture",
            plain_base,
            flags=re.I,
        )
        action_detail = plain_act or "the subjects shift their posture naturally, turning their heads with relaxed hand gestures and blinking"
        base_clause = f" ({lively_base})" if lively_base else ""
        return (
            "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
            f"integrated_multimodal_description: [Shot 1] Live-action, cinematic, starting from the exact composition and subjects shown in <Picture 1>{base_clause}, {action_detail}. {h3_cam_sentence}{dlg_inline}\n\n"
            f"overall_soundscape: {soundscape_sentence}\n\n"
            "non_diegetic_music: N/A"
        )

    core = plain_act or plain_base or "a realistic scene with gentle natural motion"
    return (
        f"integrated_multimodal_description: [Shot 1] Live-action, cinematic, {core}. {h3_cam_sentence}{dlg_inline}\n\n"
        f"overall_soundscape: {soundscape_sentence}\n\n"
        "non_diegetic_music: N/A"
    )


def pick_prompt_node(workflow, pinned_id=None):
    ensure_api_workflow(workflow)
    candidates = text_nodes(workflow)
    if not candidates:
        raise RuntimeError("workflow 里找不到带 text/prompt 输入的节点")
    if pinned_id is not None:
        for node_id, node in candidates:
            if node_id == str(pinned_id):
                return node_id, node
        raise RuntimeError("prompt_node %r 不在 workflow 节点里" % (pinned_id,))
    text_encode = [
        (i, n) for i, n in candidates if "TextEncode" in (n.get("class_type") or "")
    ]
    pool = text_encode or candidates
    return max(pool, key=lambda kv: len(kv[1]["inputs"].get(text_key(kv[1])) or ""))


def build_shot_workflow(template, shot, prompt_node_id, seed):
    wf = copy.deepcopy(template)
    node = wf[prompt_node_id]
    node["inputs"][text_key(node) or "text"] = shot["prompt"]
    for n in wf.values():
        if not isinstance(n, dict):
            continue
        inputs = n.get("inputs") or {}
        if isinstance(inputs.get("seed"), int):
            inputs["seed"] = seed
        if isinstance(inputs.get("noise_seed"), int):
            inputs["noise_seed"] = seed
        if isinstance(inputs.get("filename_prefix"), str):
            inputs["filename_prefix"] = shot["id"]
    return wf


def _aspect_selector_label(width, height):
    """将画幅像素尺寸映射为 ComfyUI ResolutionSelector 支持的比例标签。"""
    try:
        w = int(width or 1344)
        h = int(height or 768)
    except (TypeError, ValueError):
        return "16:9 (Widescreen)"
    if w <= 0 or h <= 0:
        return "16:9 (Widescreen)"
    ratio = w / h
    choices = [
        (16 / 9, "16:9 (Widescreen)"),
        (9 / 16, "9:16 (Portrait Widescreen)"),
        (1.0, "1:1 (Square)"),
        (4 / 3, "4:3 (Standard)"),
        (3 / 4, "3:4 (Portrait Standard)"),
    ]
    return min(choices, key=lambda item: abs(item[0] - ratio))[1]


def _resolve_h3_native_canvas(width, height):
    """按 MiniMax H3 官方 768p 原生网格（BASE_SHORT_EDGE=768, MAX_PIXELS=768*1344, step=32）计算精确尺寸。"""
    try:
        w = max(32, int(width or 1344))
        h = max(32, int(height or 768))
    except (TypeError, ValueError):
        w, h = 1344, 768
    ratio = w / h
    if abs(ratio - 1.0) < 0.05:
        return 992, 992
    base_short = 768
    max_pixels = 768 * 1344
    if ratio >= 1.0:
        nom_w, nom_h = base_short * ratio, float(base_short)
    else:
        nom_w, nom_h = float(base_short), base_short / ratio
    if nom_w * nom_h > max_pixels:
        s = math.sqrt(max_pixels / (nom_w * nom_h))
        nom_w, nom_h = nom_w * s, nom_h * s
    cw = max(32, round(nom_w / 32) * 32)
    ch = max(32, round(nom_h / 32) * 32)
    return int(cw), int(ch)


def build_video_workflow(
    template,
    prompt,
    seed=42,
    duration=5.0,
    width=1344,
    height=768,
    first_frame_name=None,
    filename_prefix="video/comfy_studio",
    megapixels=0.4,
    use_turbo_lora=True,
):
    """基于 MiniMax H3 API 模板构建文生视频或图生视频（first_frame）工作流。"""
    wf = copy.deepcopy(template)
    prompt_node_id, prompt_node = pick_prompt_node(wf)
    prompt_node["inputs"][text_key(prompt_node) or "prompt"] = (prompt or "").strip()

    try:
        dur = max(3.0, min(10.0, float(duration or 5.0)))
    except (TypeError, ValueError):
        dur = 5.0
    try:
        seed_val = max(0, int(seed))
    except (TypeError, ValueError):
        seed_val = 42
    try:
        mp = float(megapixels or 0.4)
    except (TypeError, ValueError):
        mp = 0.4

    if not use_turbo_lora:
        if "140:139" in wf:
            wf["140:139"]["inputs"]["value"] = False
        if "140:135" in wf:
            wf["140:135"]["inputs"]["on_true"] = ["140:127", 0]
        wf.pop("140:134", None)

    aspect_label = _aspect_selector_label(width, height)
    native_canvas = _resolve_h3_native_canvas(width, height) if mp >= 0.9 else None
    first_frame_node_id = "m2_first_frame"
    if first_frame_name:
        wf[first_frame_node_id] = {
            "inputs": {"image": first_frame_name},
            "class_type": "LoadImage",
            "_meta": {"title": "加载首帧图"},
        }

    for node_id, n in list(wf.items()):
        if not isinstance(n, dict):
            continue
        cls = n.get("class_type") or ""
        inputs = n.get("inputs") or {}
        title = ((n.get("_meta") or {}).get("title") or "").lower()
        if cls == "ResolutionSelector":
            inputs["aspect_ratio"] = aspect_label
            inputs["megapixels"] = mp
            inputs["multiple"] = 32
        elif cls == "PrimitiveFloat" and ("duration" in title or node_id == "140:133"):
            inputs["value"] = dur
        elif cls == "MiniMaxH3ImageToVideo":
            if native_canvas is not None:
                inputs["width"] = native_canvas[0]
                inputs["height"] = native_canvas[1]
            if first_frame_name:
                inputs["first_frame"] = [first_frame_node_id, 0]
            else:
                inputs.pop("first_frame", None)
        if isinstance(inputs.get("seed"), int):
            inputs["seed"] = seed_val
        if isinstance(inputs.get("noise_seed"), int):
            inputs["noise_seed"] = seed_val
        if isinstance(inputs.get("filename_prefix"), str):
            inputs["filename_prefix"] = filename_prefix

    if native_canvas is not None:
        wf.pop("115", None)

    return wf


def build_ref2v_workflow(
    template,
    prompt,
    ref_image_names,
    ref_audio_names=None,
    seed=42,
    duration=5.0,
    width=1344,
    height=768,
    filename_prefix="video/comfy_studio_r2v",
    megapixels=0.4,
    unet_name=None,
    lora_name=None,
    clip_name=None,
    video_vae_name=None,
    audio_vae_name=None,
    ref_image_size="match",
    use_turbo_lora=True,
):
    """
    基于 MiniMax H3 Ref2VA API 模板构建多角色参考直出视频工作流：
    通过 MiniMaxH3ReferenceToVideo 的 V3 动态槽位 ref_images.ref_image_0..N 注入单人参考图，
    可选通过 ref_audios.ref_audio_0..M (LoadAudio) 注入角色原声样本，对应 <Picture i> 与 <Audio j>。
    """
    refs = [r for r in (ref_image_names or []) if isinstance(r, str) and r.strip()][:5]
    if not refs:
        raise ValueError("MiniMax H3 Ref2VA 需要至少 1 张角色或场景参考图")
    aud_refs = [a for a in (ref_audio_names or []) if isinstance(a, str) and a.strip()][:3]

    wf = copy.deepcopy(template)
    try:
        dur = max(3.0, min(10.0, float(duration or 5.0)))
    except (TypeError, ValueError):
        dur = 5.0
    try:
        seed_val = max(0, int(seed))
    except (TypeError, ValueError):
        seed_val = 42
    try:
        mp = float(megapixels or 0.4)
    except (TypeError, ValueError):
        mp = 0.4

    aspect_label = _aspect_selector_label(width, height)
    native_canvas = _resolve_h3_native_canvas(width, height) if mp >= 0.9 else None

    if "140:127" in wf and unet_name:
        wf["140:127"]["inputs"]["unet_name"] = unet_name
    if "140:128" in wf and clip_name:
        wf["140:128"]["inputs"]["clip_name"] = clip_name
    if "140:119" in wf and video_vae_name:
        wf["140:119"]["inputs"]["vae_name"] = video_vae_name
    if "140:120" in wf and audio_vae_name:
        wf["140:120"]["inputs"]["vae_name"] = audio_vae_name

    # 若检测到配套 Ref2V Turbo LoRA 且允许启用，则使用 8 步加速；否则走完整 20 步原生非蒸馏采样
    if lora_name and use_turbo_lora:
        if "140:134" in wf:
            wf["140:134"]["inputs"]["lora_name"] = lora_name
        if "140:139" in wf:
            wf["140:139"]["inputs"]["value"] = True
    else:
        if "140:139" in wf:
            wf["140:139"]["inputs"]["value"] = False
        if "140:135" in wf:
            wf["140:135"]["inputs"]["on_true"] = ["140:127", 0]
        wf.pop("140:134", None)

    r2v_node = wf.get("140:131")
    if not isinstance(r2v_node, dict):
        raise RuntimeError("Ref2V 模板缺少 140:131 (MiniMaxH3ReferenceToVideo) 节点")

    r2v_inputs = r2v_node.setdefault("inputs", {})
    r2v_inputs["prompt"] = (prompt or "").strip()
    r2v_inputs["ref_image_size"] = "max" if ref_image_size == "max" else "match"
    if native_canvas is not None:
        r2v_inputs["width"] = native_canvas[0]
        r2v_inputs["height"] = native_canvas[1]

    # 清理旧的动态槽位并按 0-indexed 注入 ref_images.ref_image_0..N 与 ref_audios.ref_audio_0..M
    for k in list(r2v_inputs.keys()):
        if k.startswith(("ref_images.", "ref_audios.")):
            r2v_inputs.pop(k, None)

    for idx, rname in enumerate(refs):
        load_id = f"r2v_ref_load_{idx}"
        wf[load_id] = {
            "class_type": "LoadImage",
            "inputs": {"image": rname},
            "_meta": {"title": f"加载参考图 <Picture {idx + 1}>"},
        }
        r2v_inputs[f"ref_images.ref_image_{idx}"] = [load_id, 0]

    for a_idx, aname in enumerate(aud_refs):
        aload_id = f"r2v_audio_load_{a_idx}"
        wf[aload_id] = {
            "class_type": "LoadAudio",
            "inputs": {"audio": aname},
            "_meta": {"title": f"加载角色原声 <Audio {a_idx + 1}>"},
        }
        r2v_inputs[f"ref_audios.ref_audio_{a_idx}"] = [aload_id, 0]

    for node_id, n in list(wf.items()):
        if not isinstance(n, dict):
            continue
        cls = n.get("class_type") or ""
        inputs = n.get("inputs") or {}
        title = ((n.get("_meta") or {}).get("title") or "").lower()
        if cls == "ResolutionSelector":
            inputs["aspect_ratio"] = aspect_label
            inputs["megapixels"] = mp
            inputs["multiple"] = 32
        elif cls == "PrimitiveFloat" and ("duration" in title or node_id == "140:133"):
            inputs["value"] = dur
        if isinstance(inputs.get("seed"), int):
            inputs["seed"] = seed_val
        if isinstance(inputs.get("noise_seed"), int):
            inputs["noise_seed"] = seed_val
        if isinstance(inputs.get("filename_prefix"), str):
            inputs["filename_prefix"] = filename_prefix

    if native_canvas is not None:
        wf.pop("115", None)

    return wf


def concat_with_ffmpeg(files, final_path):
    concat_list = os.path.join(os.path.dirname(final_path), "concat.txt")
    with open(concat_list, "w", encoding="utf-8") as f:
        for p in files:
            f.write("file '%s'\n" % os.path.basename(p))
    cmd = ["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", concat_list, "-c", "copy", final_path]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError("ffmpeg 拼接失败：%s" % (r.stderr or "")[-500:])
    return final_path


def main(argv=None):
    ap = argparse.ArgumentParser(description="ComfyUI 批量分镜出片流水线")
    ap.add_argument("--shots", default="presets/kitchen_cat_shots.json", help="分镜清单 JSON")
    ap.add_argument("--workflow", default=None, help="API 格式 workflow 路径")
    ap.add_argument("--list-nodes", action="store_true", help="只列出 workflow 节点")
    ap.add_argument("--dry-run", action="store_true", help="只校验配置不提交")
    ap.add_argument("--no-concat", action="store_true", help="不自动拼接 final.mp4")
    ap.add_argument("--timeout", type=int, default=DEFAULT_TIMEOUT, help="单分镜超时秒数")
    args = ap.parse_args(argv)

    cfg = load_json(args.shots)
    shots = cfg.get("shots") or []
    if not shots:
        print("清单里没有分镜（shots 为空）", file=sys.stderr)
        return 2

    server = cfg.get("server") or DEFAULT_SERVER
    workflow_path = args.workflow or cfg.get("workflow") or "workflows/minimax_h3_video.json"
    template = load_json(workflow_path)

    if args.list_nodes:
        list_workflow_nodes(template)
        return 0

    prompt_node_id, prompt_node = pick_prompt_node(template, cfg.get("prompt_node"))
    key = text_key(prompt_node)
    print("提示词填进节点 [%s] %s（字段：%s）" % (prompt_node_id, prompt_node.get("class_type"), key))

    # 默认按剧本文件名建立独立输出子目录，防止不同任务相互覆盖
    task_name = os.path.splitext(os.path.basename(args.shots))[0]
    out_dir = cfg.get("out_dir") or os.path.join("outputs", "videos", task_name)
    os.makedirs(out_dir, exist_ok=True)
    client_id = str(uuid.uuid4())
    rng = random.Random()
    done, failed = [], []

    for i, shot in enumerate(shots):
        seed = shot.get("seed")
        if not isinstance(seed, int) or isinstance(seed, bool):
            seed = rng.randrange(0, 2 ** 31)
        wf = build_shot_workflow(template, shot, prompt_node_id, seed)
        print("[%d/%d] %s：seed=%d" % (i + 1, len(shots), shot["id"], seed))
        if args.dry_run:
            done.append(shot["id"])
            continue
        try:
            prompt_id = queue_prompt(server, wf, client_id)
            print("  已提交，prompt_id=%s，等待生成…" % prompt_id)
            entry = wait_history(server, prompt_id, args.timeout, POLL_INTERVAL)
            saved = download_outputs(
                server,
                entry,
                out_dir,
                shot["id"],
                media_keys=("videos", "gifs", "images"),
                overwrite=True,
            )
            done.append(shot["id"])
            print("  %s 完成：%s" % (shot["id"], ", ".join(saved)))
        except Exception as e:  # noqa: BLE001
            failed.append((shot["id"], str(e)))
            print("  %s 失败：%s" % (shot["id"], e), file=sys.stderr)

    print("\n完成 %d/%d，失败 %d" % (len(done), len(shots), len(failed)))
    if failed or args.dry_run or args.no_concat:
        return 1 if failed else 0

    mp4s = [os.path.join(out_dir, s["id"] + ".mp4") for s in shots]
    mp4s = [p for p in mp4s if os.path.exists(p)]
    if len(mp4s) < 2:
        print("少于 2 个 mp4，跳过拼接。")
        return 0
    try:
        final_path = os.path.join(out_dir, "final.mp4")
        concat_with_ffmpeg(mp4s, final_path)
        print("已拼成 %s（%d 个片段）" % (final_path, len(mp4s)))
    except Exception as e:  # noqa: BLE001
        print("拼接失败：%s" % e)
    return 0


if __name__ == "__main__":
    sys.exit(main())
