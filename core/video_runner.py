#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
ComfyUI 批量分镜出片流水线 —— MiniMax H3 + FFmpeg 无损拼接
用法：
    python -m core.video_runner --shots presets/kitchen_cat_shots.json
"""

import argparse
import copy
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


def _extract_or_default_audio_cue(action_text, scene_text, has_dialogue=False):
    for src in (action_text, scene_text):
        if not src:
            continue
        m = re.search(r"\bAudio\s*:\s*([^\n]+)", src, flags=re.I)
        if m:
            cue = m.group(1).strip(" ,.")
            cleaned_action = re.sub(r"\bAudio\s*:\s*[^\n]+", "", action_text, flags=re.I).strip(" ,.")
            if has_dialogue:
                cue = re.sub(r"\bno\s+(?:spoken\s+)?(?:speech|dialogue|voiceover)\b\s*,?", "", cue, flags=re.I).strip(" ,.")
            return cleaned_action, cue
    default_tail = "no background music" if has_dialogue else "no background music, no spoken dialogue"
    return (
        action_text,
        f"realistic natural environmental ambience and subtle physical foley matching the movement in the scene, {default_tail}",
    )


def _format_h3_dialogue(dialogue_text, dialogue_lang="", ref_labels=None, audio_slot_map=None):
    """
    将分镜里的角色台词解析为 MiniMax H3 Ref2VA 原生 <Audio j> 音色绑定 + <d>lang:xx ... </d> 口型对白语法。
    支持：
    - "[Character 1]: Jesse, look at this! | [Character 2]: Yo Mr. White!"
    - "老白：你看这煎饼真讲究。"
    - 未写说话人前缀时默认归属第 1 个角色。
    返回: (voice_header_str, dialogue_lines_str, has_spoken_lines)
    """
    raw = (dialogue_text or "").strip()
    slot_map = dict(audio_slot_map or {})
    labels = [str(x or "").strip() for x in (ref_labels or [])]

    voice_bindings = []
    for pic_num in sorted(slot_map.keys()):
        aud_num = slot_map[pic_num]
        voice_bindings.append(
            f"<Picture {pic_num}> speaks with the exact voice timbre, pitch, and cadence of <Audio {aud_num}>."
        )
    voice_header = " ".join(voice_bindings)

    if not raw:
        return voice_header, "", False

    segments = [seg.strip() for seg in re.split(r"\s*(?:\||\n)+\s*", raw) if seg.strip()]
    rendered_turns = []
    spoken_speakers = set()

    for seg in segments:
        speaker_idx = 0
        line_body = seg

        # 匹配标准占位符前缀：[Character 1]: / <Picture 2>: / 角色1：
        m_std = re.match(
            r"^(?:\[\s*(?:Character|Role|Image|Picture)\s*(\d+)\s*\]|<\s*(?:Picture|Image|Character)\s*(\d+)\s*>|(?:Character|角色|人物)\s*(\d+))\s*[:：]\s*(.+)$",
            seg,
            flags=re.I,
        )
        if m_std:
            num = int(m_std.group(1) or m_std.group(2) or m_std.group(3) or 1)
            speaker_idx = max(0, num - 1)
            line_body = m_std.group(4).strip()
        else:
            for idx, cname in enumerate(labels):
                if not cname:
                    continue
                m_custom = re.match(rf"^{re.escape(cname)}\s*[:：]\s*(.+)$", seg, flags=re.I)
                if m_custom:
                    speaker_idx = idx
                    line_body = m_custom.group(1).strip()
                    break

        # 若用户自己已写了 <d>...</d> 则剥离外层避免重复嵌套
        line_body = re.sub(r"^<d>\s*(?:lang\s*:\s*[a-z]+\s*)?", "", line_body, flags=re.I)
        line_body = re.sub(r"</d>$", "", line_body, flags=re.I).strip().strip('"“”')
        if not line_body:
            continue

        has_cjk = bool(re.search(r"[\u4e00-\u9fff]", line_body))
        lang_code = "zh" if (has_cjk or str(dialogue_lang).lower() == "zh") else "en"
        pic_num = speaker_idx + 1
        pic_tag = f"<Picture {pic_num}>"
        aud_num = slot_map.get(pic_num)
        voice_clause = f" (in the voice of <Audio {aud_num}>, natural lip-sync)" if aud_num else " (natural lip-sync)"
        rendered_turns.append(f"{pic_tag}{voice_clause} speaks: <d>lang:{lang_code} {line_body} </d>")
        spoken_speakers.add(speaker_idx)

    if not rendered_turns:
        return voice_header, "", False

    # 若画面有第 2 个角色但本镜只有 1 个人说话，显式约束另一人倾听不乱动嘴
    if len(labels) >= 2 and len(spoken_speakers) == 1:
        only_spk = next(iter(spoken_speakers))
        other_idx = 1 if only_spk == 0 else 0
        rendered_turns.append(
            f"While <Picture {only_spk + 1}> speaks, <Picture {other_idx + 1}> listens attentively with closed lips and natural facial reactions."
        )

    return voice_header, " ".join(rendered_turns), True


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
):
    """
    构造适配不同视频后端的高自然度动态与原声对白提示词：
    - local_r2v: MiniMax H3 Ref2VA（<Picture 1>/<Picture 2> + <Audio 1>/<Audio 2> + <d> 台词口型同步）
    - local_i2v / local_t2v: MiniMax H3 FL2VA（[0s-Xs] 导演脚本 + 错峰动作 + Audio 音效引导）
    - bailian_r2v: 百炼万相 R2V（character1 / character2 槽位绑定）
    - bailian_i2v / bailian_t2v: 百炼万相 I2V/T2V（强化主体微动作与自然肢体交互）
    """
    raw_action = _strip_stiff_phrases(video_prompt)
    raw_base = _strip_stiff_phrases(base_prompt)
    clean_prefix = (prefix or "").strip().strip(" ,.")
    camera_cue = VIDEO_CAMERA_CUES.get((motion or "").strip().lower(), "steady natural handheld camera")
    has_dlg_input = bool((dialogue or "").strip())
    try:
        dur = max(3.0, min(10.0, float(duration or 5.0)))
    except (TypeError, ValueError):
        dur = 5.0
    mid = round(dur * 0.45, 1)
    dur_str = f"{int(dur)}s" if abs(dur - round(dur)) < 0.05 else f"{dur:.1f}s"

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

    # 2. 本地 MiniMax H3 Ref2VA（<Picture 1> / <Picture 2> + <Audio 1> / <Audio 2> + 时间轴 + 对白口型）
    if target_engine == "local_r2v":
        voice_header, dlg_block, has_spoken = _format_h3_dialogue(
            dialogue,
            dialogue_lang=dialogue_lang,
            ref_labels=ref_labels,
            audio_slot_map=audio_slot_map,
        )
        act_no_aud, audio_cue = _extract_or_default_audio_cue(
            raw_action, raw_base, has_dialogue=has_spoken
        )
        audio_cue = map_ref_character_tokens(audio_cue, ref_labels=ref_labels, target="h3_r2v")
        scene_mapped = map_ref_character_tokens(raw_base, ref_labels=ref_labels, target="h3_r2v")
        act_mapped = map_ref_character_tokens(act_no_aud, ref_labels=ref_labels, target="h3_r2v")

        if ref_count >= 2 and "<picture 1>" not in f"{scene_mapped} {act_mapped} {dlg_block}".lower():
            cast_lead = (
                "Featuring <Picture 1> on the left and <Picture 2> beside them, preserving each person's exact facial identity and outfit without blending."
            )
        elif ref_count == 1 and "<picture 1>" not in f"{scene_mapped} {act_mapped} {dlg_block}".lower():
            cast_lead = "Featuring the exact person(s) from <Picture 1> with identical facial features and outfit."
        else:
            cast_lead = ""

        style_lead = clean_prefix or "Cinematic live-action 35mm look, natural lighting, realistic everyday motion"
        has_timeline = bool(re.search(r"\[\s*\d+(?:\.\d+)?s\s*[-–]", act_mapped))
        if has_timeline:
            scene_line = f"Scene: {scene_mapped}.\n" if scene_mapped else ""
            timeline_block = f"{scene_line}{act_mapped}"
        elif act_mapped and scene_mapped:
            timeline_block = (
                f"[0s-{mid}s] {scene_mapped}.\n"
                f"[{mid}s-{dur_str}] {act_mapped}, with natural staggered gestures, blinking, and lifelike background movement."
            )
        else:
            body = act_mapped or scene_mapped or "<Picture 1> moves naturally with expressive gestures and warm reactions"
            timeline_block = f"[0s-{dur_str}] {body}, natural asynchronous gestures, subtle head turns, and realistic ambient activity."

        if has_spoken and dlg_block:
            timeline_block = f"{timeline_block}\nDialogue: {dlg_block}"
            audio_line = f"clear natural spoken dialogue matching the reference voice timbre(s), layered over {audio_cue}"
        else:
            audio_line = audio_cue

        header_parts = [p for p in (f"{style_lead}.", cast_lead, voice_header if has_spoken else "") if p]
        header = " ".join(header_parts).strip()
        return (
            f"{header}\n\n"
            f"{timeline_block}\n\n"
            f"Camera: {camera_cue}, smooth natural framing.\n"
            f"Audio: {audio_line}.\n"
            "No text, subtitles, logos or watermarks, no morphing or frozen statues."
        )

    # 3. 百炼万相 I2V / T2V
    if target_engine in ("bailian_i2v", "bailian_t2v"):
        act_no_aud, _ = _extract_or_default_audio_cue(raw_action, raw_base, has_dialogue=has_dlg_input)
        plain_act = map_ref_character_tokens(act_no_aud, ref_labels=ref_labels, target="plain")
        plain_base = map_ref_character_tokens(raw_base, ref_labels=ref_labels, target="plain")
        if has_first_frame:
            if plain_act:
                return f"{plain_act}, natural staggered body language, expressive facial micro-reactions and lively background activity, {camera_cue}"
            lively = re.sub(r"\bstanding\b", "shifting weight naturally and gesturing while talking", plain_base, flags=re.I)
            return (
                "Natural lifelike motion: the characters turn their heads, gesture asymmetrically with their hands, "
                f"blink and exchange natural expressions while background people and elements move organically. {lively}, {camera_cue}"
            )
        core = plain_act or plain_base or "cinematic natural character movement"
        parts = [p for p in (clean_prefix, core, camera_cue) if p]
        return ", ".join(parts)

    # 4. 本地 MiniMax H3 FL2VA（首帧图生视频 I2V / 纯文生视频 T2V）
    act_no_aud, audio_cue = _extract_or_default_audio_cue(raw_action, raw_base, has_dialogue=has_dlg_input)
    plain_act = map_ref_character_tokens(act_no_aud, ref_labels=ref_labels, target="plain")
    plain_base = map_ref_character_tokens(raw_base, ref_labels=ref_labels, target="plain")

    if has_first_frame:
        lively_base = re.sub(
            r"\bstanding\b",
            "conversing with relaxed posture",
            plain_base,
            flags=re.I,
        )
        has_timeline = bool(re.search(r"\[\s*\d+(?:\.\d+)?s\s*[-–]", plain_act))
        if has_timeline:
            timeline_block = plain_act
        elif plain_act:
            timeline_block = (
                f"[0s-{mid}s] Starting smoothly from the first frame, {plain_act}.\n"
                f"[{mid}s-{dur_str}] Characters continue their natural staggered gestures, subtle head turns, blinking, and genuine facial expressions while background steam and activity flow continuously."
            )
        else:
            scene_clause = f" in the scene ({lively_base})" if lively_base else ""
            timeline_block = (
                f"[0s-{mid}s] The subjects{scene_clause} shift their posture naturally, turning their heads with relaxed hand gestures and blinking.\n"
                f"[{mid}s-{dur_str}] Subtle asynchronous reactions, natural breathing, and active movement in the surrounding environment."
            )
        return (
            "Cinematic live-action motion, natural human physics, realistic texture.\n\n"
            f"{timeline_block}\n\n"
            f"Camera: {camera_cue}.\n"
            f"Audio: {audio_cue}.\n"
            "No text, subtitles, logos or watermarks, no morphing or extra limbs."
        )

    core = plain_act or plain_base or "gentle natural motion, subtle ambient sound, cinematic"
    lead = clean_prefix or "Cinematic live-action look, natural warm light"
    return (
        f"{lead}.\n\n"
        f"[0s-{dur_str}] {core}.\n\n"
        f"Camera: {camera_cue}.\n"
        f"Audio: {audio_cue}.\n"
        "No text, subtitles, logos or watermarks."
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

    aspect_label = _aspect_selector_label(width, height)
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
            inputs["megapixels"] = float(megapixels or 0.4)
            inputs["multiple"] = 32
        elif cls == "PrimitiveFloat" and ("duration" in title or node_id == "140:133"):
            inputs["value"] = dur
        elif cls == "MiniMaxH3ImageToVideo":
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
):
    """
    基于 MiniMax H3 Ref2VA API 模板构建多角色参考直出视频工作流：
    通过 MiniMaxH3ReferenceToVideo 的 V3 动态槽位 ref_images.ref_image_0..N 注入单人参考图，
    可选通过 ref_audios.ref_audio_0..M (LoadAudio) 注入角色原声样本，对应 <Picture i> 与 <Audio j>。
    """
    refs = [r for r in (ref_image_names or []) if isinstance(r, str) and r.strip()][:5]
    if not refs:
        raise ValueError("MiniMax H3 Ref2VA 需要至少 1 张角色或场景参考图")
    aud_refs = [a for a in (ref_audio_names or []) if isinstance(a, str) and a.strip()][:5]

    wf = copy.deepcopy(template)
    try:
        dur = max(3.0, min(10.0, float(duration or 5.0)))
    except (TypeError, ValueError):
        dur = 5.0
    try:
        seed_val = max(0, int(seed))
    except (TypeError, ValueError):
        seed_val = 42

    aspect_label = _aspect_selector_label(width, height)

    if "140:127" in wf and unet_name:
        wf["140:127"]["inputs"]["unet_name"] = unet_name
    if "140:128" in wf and clip_name:
        wf["140:128"]["inputs"]["clip_name"] = clip_name
    if "140:119" in wf and video_vae_name:
        wf["140:119"]["inputs"]["vae_name"] = video_vae_name
    if "140:120" in wf and audio_vae_name:
        wf["140:120"]["inputs"]["vae_name"] = audio_vae_name

    # 若检测到配套 Ref2V Turbo LoRA 则启用 8 步加速，否则优雅回退 20 步基础采样（防止缺 LoRA 报错）
    if lora_name:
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
            inputs["megapixels"] = float(megapixels or 0.4)
            inputs["multiple"] = 32
        elif cls == "PrimitiveFloat" and ("duration" in title or node_id == "140:133"):
            inputs["value"] = dur
        if isinstance(inputs.get("seed"), int):
            inputs["seed"] = seed_val
        if isinstance(inputs.get("noise_seed"), int):
            inputs["noise_seed"] = seed_val
        if isinstance(inputs.get("filename_prefix"), str):
            inputs["filename_prefix"] = filename_prefix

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
