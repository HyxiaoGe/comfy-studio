#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
大模型分镜解说词客户端（纯 Python 标准库，默认对接 DeepSeek / OpenAI 兼容接口）
"""

import json
import os
import re
import urllib.error
import urllib.request

from core.prompt_lib import get_prompts
from core.prompt_rules import enforce_h3_rules, recommend_duration

DEFAULT_BASE_URL = "https://api.deepseek.com"
DEFAULT_MODEL = "deepseek-chat"


def load_dotenv(env_path):
    """轻量读取 .env 文件到 os.environ（不覆盖已存在的环境变量）。"""
    if not env_path or not os.path.isfile(env_path):
        return
    with open(env_path, "r", encoding="utf-8") as f:
        for raw_line in f:
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, val = line.split("=", 1)
            key = key.strip()
            val = val.strip().strip('"').strip("'")
            if key and key not in os.environ:
                os.environ[key] = val


def get_llm_config():
    api_key = (
        os.environ.get("LLM_API_KEY")
        or os.environ.get("DEEPSEEK_API_KEY")
        or ""
    ).strip()
    base_url = (os.environ.get("LLM_BASE_URL") or DEFAULT_BASE_URL).strip().rstrip("/")
    model = (os.environ.get("LLM_MODEL") or DEFAULT_MODEL).strip()
    return {
        "api_key": api_key,
        "base_url": base_url,
        "model": model,
    }


def is_llm_configured():
    return bool(get_llm_config()["api_key"])


def _chat_endpoint(base_url):
    if base_url.endswith("/chat/completions"):
        return base_url
    if base_url.endswith("/v1"):
        return base_url + "/chat/completions"
    return base_url + "/v1/chat/completions"


def _extract_json_obj(text):
    cleaned = (text or "").strip()
    fence = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", cleaned, re.S)
    if fence:
        cleaned = fence.group(1)
    else:
        brace = re.search(r"\{.*\}", cleaned, re.S)
        if brace:
            cleaned = brace.group(0)
    return json.loads(cleaned)


def h3_iron_rules(rule_packs=()):
    """H3 音画编译铁律文本（prompts/base/llm.toml，规则包可追加条目），返回 (text, {rule_id: 序号})。"""
    return get_prompts(rule_packs).iron_rules()


def _chat_json(messages, temperature=0.6, timeout=120, cfg=None):
    """调用 OpenAI 兼容接口并解析 JSON 对象回复；返回 (parsed_dict, model_name)。"""
    cfg = cfg or get_llm_config()
    if not cfg.get("api_key"):
        raise RuntimeError(
            "未配置 DEEPSEEK_API_KEY（或 LLM_API_KEY），请先在项目根目录 .env 或环境变量中设置"
        )
    payload = {
        "model": cfg["model"],
        "messages": messages,
        "temperature": temperature,
        "response_format": {"type": "json_object"},
    }
    req = urllib.request.Request(
        _chat_endpoint(cfg["base_url"]),
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        method="POST",
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {cfg['api_key']}"},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        err_body = e.read().decode("utf-8", "replace")
        raise RuntimeError(f"大模型 API 返回 HTTP {e.code}：{err_body[:400]}") from e
    except Exception as e:  # noqa: BLE001
        raise RuntimeError(f"调用大模型接口失败：{e}") from e
    choices = raw.get("choices") or []
    if not choices:
        raise RuntimeError(f"大模型返回为空：{raw}")
    content = (choices[0].get("message") or {}).get("content") or ""
    try:
        parsed = _extract_json_obj(content)
    except Exception as e:  # noqa: BLE001
        raise RuntimeError(f"大模型输出 JSON 解析失败：{content[:300]}") from e
    return parsed, raw.get("model") or cfg["model"]


def build_ref_slots(ref_images):
    slots = []
    for idx, r in enumerate((ref_images or [])[:5]):
        if not isinstance(r, dict):
            continue
        rname = str(r.get("name") or f"角色{idx + 1}").strip() or f"角色{idx + 1}"
        slots.append({
            "slot": idx + 1,
            "tag": f"[Character {idx + 1}]",
            "name": rname,
            "has_voice": bool(str(r.get("audioFilename") or r.get("audio_filename") or "").strip()),
            "persona": str(r.get("persona") or "").strip(),
        })
    return slots


def describe_ref_slots(ref_slots, rule_packs=()):
    ps = get_prompts(rule_packs)
    sl = ps.get("llm.slots")
    lines = []
    for s in ref_slots:
        extra = [sl["has_voice"] if s.get("has_voice") else sl["no_voice"]]
        if s.get("persona"):
            extra.append(ps.t("llm.slots.persona", persona=s["persona"]))
        lines.append(ps.t("llm.slots.line", tag=s["tag"], name=s["name"], extra=sl["extra_sep"].join(extra)))
    return "\n".join(lines)


def generate_narrations(title, prefix, shots, style="绘本故事", timeout=60):
    """
    根据分镜列表调用 DeepSeek 生成连贯的中文旁白解说词列表。
    shots: [{"prompt": "...", "duration": 4}, ...]
    返回: {"narrations": [...], "model": "..."}
    """
    cfg = get_llm_config()
    if not cfg["api_key"]:
        raise RuntimeError(
            "未配置 DEEPSEEK_API_KEY（或 LLM_API_KEY），请先在项目根目录 .env 或环境变量中设置"
        )
    if not shots:
        raise ValueError("shots 不能为空")

    ps = get_prompts()
    nr = ps.get("llm.narration")
    shot_lines = [
        ps.t("llm.narration.shot_line", n=idx + 1, duration=s.get("duration") or 4,
             prompt=(s.get("prompt") or "").strip() or nr["empty_shot"])
        for idx, s in enumerate(shots)
    ]
    system_msg = ps.t("llm.narration.system")
    user_msg = ps.t(
        "llm.narration.user",
        title=title or nr["default_title"], style=style or nr["default_style"],
        prefix=prefix or nr["no_prefix"], count=len(shots), shots="\n".join(shot_lines),
    )
    payload = {
        "model": cfg["model"],
        "messages": [
            {"role": "system", "content": system_msg},
            {"role": "user", "content": user_msg},
        ],
        "temperature": 0.7,
        "response_format": {"type": "json_object"},
    }

    url = _chat_endpoint(cfg["base_url"])
    req = urllib.request.Request(
        url,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        method="POST",
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {cfg['api_key']}",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        err_body = e.read().decode("utf-8", "replace")
        raise RuntimeError(f"DeepSeek API 返回 HTTP {e.code}：{err_body[:400]}") from e
    except Exception as e:  # noqa: BLE001
        raise RuntimeError(f"调用大模型接口失败：{e}") from e

    choices = raw.get("choices") or []
    if not choices:
        raise RuntimeError(f"大模型返回为空：{raw}")
    content = (choices[0].get("message") or {}).get("content") or ""
    try:
        parsed = _extract_json_obj(content)
    except Exception as e:  # noqa: BLE001
        raise RuntimeError(f"大模型输出 JSON 解析失败：{content[:300]}") from e

    arr = parsed.get("narrations")
    if not isinstance(arr, list):
        raise RuntimeError(f"大模型未返回 narrations 数组：{parsed}")

    cleaned = [str(x).strip() for x in arr[: len(shots)]]
    while len(cleaned) < len(shots):
        cleaned.append("")

    return {
        "narrations": cleaned,
        "model": raw.get("model") or cfg["model"],
    }


VALID_MOTIONS = {"zoom_in", "zoom_out", "pan_left", "pan_right", "static"}
DEFAULT_MOTION_CYCLE = ["zoom_in", "pan_right", "zoom_out", "pan_left"]
MIN_STORYBOARD_SHOTS = 2
MAX_STORYBOARD_SHOTS = 30
MIN_STORYBOARD_DURATION = 10
MAX_STORYBOARD_DURATION = 300


def plan_storyboard_scope(shot_count=6, target_duration=0, mode="storyboard"):
    """根据目标总时长或目标镜头数，规划最终镜头数与建议单镜秒数（严格限制在安全范围内）。"""
    is_video = (mode or "storyboard").strip().lower() == "video"
    try:
        raw_dur = float(target_duration or 0)
    except (TypeError, ValueError):
        raw_dur = 0.0

    if raw_dur > 0:
        target_dur = max(
            MIN_STORYBOARD_DURATION,
            min(MAX_STORYBOARD_DURATION, int(round(raw_dur))),
        )
        if is_video:
            avg = 5 if target_dur <= 90 else (6 if target_dur <= 180 else 8)
            count = max(MIN_STORYBOARD_SHOTS, min(MAX_STORYBOARD_SHOTS, int(round(target_dur / avg))))
            per_shot = max(4, min(8, int(round(target_dur / count))))
            return count, target_dur, per_shot
        if target_dur <= 24:
            avg = 4
        elif target_dur <= 48:
            avg = 5
        elif target_dur <= 96:
            avg = 6
        elif target_dur <= 180:
            avg = 8
        elif target_dur <= 240:
            avg = 10
        else:
            avg = 12
        count = max(MIN_STORYBOARD_SHOTS, min(MAX_STORYBOARD_SHOTS, int(round(target_dur / avg))))
        per_shot = max(3, min(12, int(round(target_dur / count))))
        return count, target_dur, per_shot

    try:
        raw_cnt = int(shot_count or 6)
    except (TypeError, ValueError):
        raw_cnt = 6
    count = max(MIN_STORYBOARD_SHOTS, min(MAX_STORYBOARD_SHOTS, raw_cnt))
    return count, 0, 5 if is_video else 4


def generate_storyboard(
    idea,
    shot_count=6,
    target_duration=0,
    visual_style="",
    narration_style="绘本故事",
    mode="storyboard",
    ref_images=None,
    dialogue_mode="narration",
    timeout=120,
    rule_packs=(),
):
    """
    根据用户一句话故事创意，调用大模型一次性生成完整分镜剧本：
    标题、公共英文画风前缀、负提示词、每镜英文画面词、分镜动态动作词(video_prompt)、中文旁白、运镜与时长。
    当提供 ref_images 时自动启用「参考图优先（Reference-First）」模式：
    不在提示词中捏造人物外貌与穿搭，仅用 [Character 1] / [Character 2] 绑定空间站位与非对称动态姿态。
    """
    ps = get_prompts(rule_packs)
    sb = ps.get("llm.storyboard")
    cfg = get_llm_config()
    if not cfg["api_key"]:
        raise RuntimeError(
            "未配置 DEEPSEEK_API_KEY（或 LLM_API_KEY），请先在项目根目录 .env 或环境变量中设置"
        )
    clean_idea = (idea or "").strip()
    if not clean_idea:
        raise ValueError("请输入故事创意或主题描述")

    norm_mode = "video" if (mode or "storyboard").strip().lower() == "video" else "storyboard"
    count, target_dur, per_shot = plan_storyboard_scope(shot_count, target_duration, mode=norm_mode)
    style_hint = (visual_style or "").strip()

    norm_dlg_mode = (dialogue_mode or "narration").strip().lower()
    if norm_dlg_mode not in ("narration", "dialogue_en", "dialogue_zh"):
        norm_dlg_mode = "narration"

    ref_slots = build_ref_slots(ref_images)

    if target_dur > 0:
        narration_len_hint = ps.t("llm.storyboard.narration_len.target",
                                  chars=max(12, min(42, per_shot * 3)), per_shot=per_shot)
    else:
        narration_len_hint = ps.t(f"llm.storyboard.narration_len.{'video' if norm_mode == 'video' else 'storyboard'}")

    dlg_field_spec = ps.t(f"llm.storyboard.field_spec.{norm_dlg_mode}", narration_len=narration_len_hint)
    dlg_rules = ps.t(f"llm.storyboard.dialogue_rules.{norm_dlg_mode}")

    rr = ps.get("llm.storyboard.ref_rules")
    if ref_slots:
        slot_desc = rr["slot_desc_sep"].join(
            ps.t("llm.storyboard.ref_rules.slot_desc_item", tag=s["tag"], name=s["name"],
                 voice=rr["slot_desc_voice"] if s["has_voice"] else "")
            for s in ref_slots
        )
        ref_rules = ps.t("llm.storyboard.ref_rules.with_refs", ref_count=len(ref_slots), slot_desc=slot_desc,
                         slot_details=describe_ref_slots(ref_slots, rule_packs))
    else:
        ref_rules = ps.t("llm.storyboard.ref_rules.without_refs")

    iron_text, _ = ps.iron_rules()
    system_msg = ps.t(
        "llm.storyboard.system",
        audio_suffix=sb["audio_suffix_dialogue"] if norm_dlg_mode != "narration" else sb["audio_suffix_narration"],
        field_spec=dlg_field_spec,
        per_shot=per_shot,
        ref_rules=ref_rules,
        dialogue_rules=dlg_rules,
        iron_rules=iron_text.rstrip("\n") if norm_mode == "video" or ref_slots else "",
        count=count,
    )

    scope_line = (
        ps.t("llm.storyboard.scope_target", target=target_dur, count=count, per_shot=per_shot)
        if target_dur > 0
        else ps.t("llm.storyboard.scope_count", count=count)
    )
    ref_line = (
        ps.t("llm.storyboard.ref_line", slots=sb["ref_line_sep"].join(
            ps.t("llm.storyboard.ref_line_item", tag=s["tag"], name=s["name"]) for s in ref_slots))
        if ref_slots
        else ""
    )
    user_msg = ps.t(
        "llm.storyboard.user",
        idea=clean_idea,
        scope_line=scope_line,
        ref_line=ref_line,
        mode_label=sb["mode_video"] if norm_mode == "video" else sb["mode_storyboard"],
        dialogue_mode_label=sb["dialogue_mode_labels"][norm_dlg_mode],
        narration_style=narration_style or sb["default_narration_style"],
        style_hint=style_hint or sb["default_style_hint"],
    )

    payload = {
        "model": cfg["model"],
        "messages": [
            {"role": "system", "content": system_msg},
            {"role": "user", "content": user_msg},
        ],
        "temperature": 0.72,
        "response_format": {"type": "json_object"},
    }

    url = _chat_endpoint(cfg["base_url"])
    req = urllib.request.Request(
        url,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        method="POST",
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {cfg['api_key']}",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        err_body = e.read().decode("utf-8", "replace")
        raise RuntimeError(f"DeepSeek API 返回 HTTP {e.code}：{err_body[:400]}") from e
    except Exception as e:  # noqa: BLE001
        raise RuntimeError(f"调用大模型接口失败：{e}") from e

    choices = raw.get("choices") or []
    if not choices:
        raise RuntimeError(f"大模型返回为空：{raw}")
    content = (choices[0].get("message") or {}).get("content") or ""
    try:
        parsed = _extract_json_obj(content)
    except Exception as e:  # noqa: BLE001
        raise RuntimeError(f"大模型输出 JSON 解析失败：{content[:300]}") from e

    raw_shots = parsed.get("shots")
    if not isinstance(raw_shots, list) or not raw_shots:
        raise RuntimeError(f"大模型未返回有效的 shots 分镜列表：{parsed}")

    shots = []
    for idx, item in enumerate(raw_shots[:count]):
        if not isinstance(item, dict):
            continue
        motion = str(item.get("motion") or "").strip().lower()
        if motion not in VALID_MOTIONS:
            motion = DEFAULT_MOTION_CYCLE[idx % len(DEFAULT_MOTION_CYCLE)]
        try:
            dur = int(round(float(item.get("duration") or per_shot)))
        except (TypeError, ValueError):
            dur = per_shot
        dur = max(3, min(12, dur))
        dlg_val = str(item.get("dialogue") or "").strip() if norm_dlg_mode != "narration" else ""
        dlg_lang = (
            "en"
            if norm_dlg_mode == "dialogue_en"
            else ("zh" if norm_dlg_mode == "dialogue_zh" else "")
        )
        scene_zh = str(item.get("scene_zh") or item.get("sceneZh") or "").strip()
        fixed = enforce_h3_rules({
            "prompt": str(item.get("prompt") or "").strip(),
            "video_prompt": str(item.get("video_prompt") or item.get("videoPrompt") or "").strip(),
            "dialogue": dlg_val,
            "scene_zh": scene_zh,
            "duration": dur,
        }, ref_slots, rule_packs)
        shots.append({
            "scene_zh": scene_zh,
            "prompt": fixed["prompt"],
            "video_prompt": fixed["video_prompt"],
            "dialogue": fixed["dialogue"],
            "dialogue_lang": dlg_lang if dlg_val else "",
            "narration": str(item.get("narration") or "").strip(),
            "motion": motion,
            "duration": max(3, min(12, int(fixed["duration"]))),
        })

    if not shots:
        raise RuntimeError("大模型生成的分镜列表为空")

    default_neg = sb["negative_with_refs"] if ref_slots or norm_mode == "video" else sb["negative_plain"]
    return {
        "storyboard": {
            "title": str(parsed.get("title") or clean_idea[:16]).strip(),
            "prefix": str(parsed.get("prefix") or style_hint).strip(),
            "negative_prompt": str(parsed.get("negative_prompt") or default_neg).strip(),
            "shots": shots,
        },
        "model": raw.get("model") or cfg["model"],
    }


def suggest_bgm_tags(title="", prefix="", narrations=None, timeout=45):
    """根据项目标题、画风和旁白，推荐适合 ACE-Step 1.5 生成纯音乐 BGM 的英文 tags 与 bpm。"""
    cfg = get_llm_config()
    if not cfg["api_key"]:
        raise RuntimeError(
            "未配置 DEEPSEEK_API_KEY（或 LLM_API_KEY），请先在项目根目录 .env 或环境变量中设置"
        )
    ps = get_prompts()
    bg = ps.get("llm.bgm")
    narr_text = bg["narration_sep"].join(str(x).strip() for x in (narrations or []) if str(x).strip())[:500]
    system_msg = ps.t("llm.bgm.system")
    user_msg = ps.t(
        "llm.bgm.user",
        title=(title or "").strip() or bg["default_title"],
        prefix=(prefix or "").strip()[:240],
        narrations=narr_text or bg["no_narrations"],
    )
    payload = {
        "model": cfg["model"],
        "messages": [
            {"role": "system", "content": system_msg},
            {"role": "user", "content": user_msg},
        ],
        "temperature": 0.6,
        "response_format": {"type": "json_object"},
    }
    req = urllib.request.Request(
        _chat_endpoint(cfg["base_url"]),
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        method="POST",
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {cfg['api_key']}",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        err_body = e.read().decode("utf-8", "replace")
        raise RuntimeError(f"DeepSeek API 返回 HTTP {e.code}：{err_body[:300]}") from e
    except Exception as e:  # noqa: BLE001
        raise RuntimeError(f"调用大模型接口失败：{e}") from e

    choices = raw.get("choices") or []
    content = (choices[0].get("message") or {}).get("content") or "" if choices else ""
    parsed = _extract_json_obj(content)
    tags = str(parsed.get("tags") or "").strip()
    if not tags:
        raise RuntimeError("大模型未返回有效的配乐风格描述")
    try:
        bpm = max(60, min(140, int(round(float(parsed.get("bpm") or 92)))))
    except (TypeError, ValueError):
        bpm = 92
    return {
        "tags": tags,
        "bpm": bpm,
        "model": raw.get("model") or cfg["model"],
    }


def _shot_brief_for_compile(s, idx):
    return {
        "uid": str(s.get("uid") or f"idx_{idx}"),
        "shot_no": idx + 1,
        "scene_zh": str(s.get("scene_zh") or s.get("sceneZh") or "").strip(),
        "dialogue": str(s.get("dialogue") or "").strip(),
        "narration": str(s.get("narration") or "").strip(),
        "duration": s.get("duration") or 5,
        "motion": str(s.get("motion") or "").strip(),
        "old_prompt": str(s.get("prompt") or "").strip(),
        "old_video_prompt": str(s.get("video_prompt") or s.get("videoPrompt") or "").strip(),
    }


def compile_shots_prompts(prefix, ref_images, shots, dialogue_mode="dialogue_en", llm_call=None,
                          mode="compile", timeout=120, rule_packs=()):
    """
    增量编译器：把导演手改的中文画面（scene_zh）+ 结构化对白批量编译为 H3 英文 prompt / video_prompt，
    并返回建议秒数。mode="extract_zh" 时反向从旧英文提示词提取中文画面描述（兼容历史项目）。
    llm_call(messages) -> dict 可注入（测试用）；默认走 _chat_json。
    返回 {"shots": [{uid, prompt, video_prompt, dialogue, scene_zh, recommended_duration, warnings}], "model": str}
    """
    clean = [s for s in (shots or []) if isinstance(s, dict)]
    if not clean:
        raise ValueError("shots 不能为空")
    if len(clean) > 30:
        raise ValueError("单次最多编译 30 个镜头")
    ps = get_prompts(rule_packs)
    ref_slots = build_ref_slots(ref_images)
    slots_text = describe_ref_slots(ref_slots, rule_packs)
    briefs = [_shot_brief_for_compile(s, i) for i, s in enumerate(clean)]
    norm_dm = dialogue_mode if dialogue_mode in ("narration", "dialogue_en", "dialogue_zh") else "dialogue_en"
    model_name = "injected"

    def _call(messages, temperature):
        nonlocal model_name
        if llm_call is not None:
            return llm_call(messages)
        parsed, model_name = _chat_json(messages, temperature=temperature, timeout=timeout)
        return parsed

    if mode == "extract_zh":
        system_msg = ps.t("llm.extract_zh.system")
        user_msg = ps.t("llm.extract_zh.user", slots=slots_text or ps.get("llm.extract_zh.no_slots"),
                        briefs=json.dumps(briefs, ensure_ascii=False))
        parsed = _call([{"role": "system", "content": system_msg}, {"role": "user", "content": user_msg}], 0.4)
        items = [x for x in (parsed.get("shots") or []) if isinstance(x, dict)]
        by_uid = {str(x.get("uid")): x for x in items}
        out = []
        for i, b in enumerate(briefs):
            hit = by_uid.get(b["uid"]) or (items[i] if i < len(items) else {})
            out.append({"uid": b["uid"], "scene_zh": str(hit.get("scene_zh") or "").strip()})
        return {"shots": out, "model": model_name}

    iron_text, rule_no = ps.iron_rules()
    system_msg = ps.t(
        "llm.compile.system",
        iron_rules=iron_text.rstrip("\n"),
        dialogue_rule=ps.t(f"llm.compile.dialogue_rules.{norm_dm}"),
        anti_truncation_no=rule_no.get("anti_truncation", ""),
    )
    user_msg = ps.t(
        "llm.compile.user",
        prefix=prefix or ps.get("llm.compile.no_prefix"),
        slots=slots_text or ps.get("llm.compile.no_slots"),
        count=len(briefs),
        briefs=json.dumps(briefs, ensure_ascii=False, indent=1),
    )
    parsed = _call([{"role": "system", "content": system_msg}, {"role": "user", "content": user_msg}], 0.45)
    items = [x for x in (parsed.get("shots") or []) if isinstance(x, dict)]
    by_uid = {str(x.get("uid")): x for x in items}
    out = []
    for i, b in enumerate(briefs):
        hit = by_uid.get(b["uid"]) or (items[i] if i < len(items) else None)
        if not hit:
            raise RuntimeError(f"编译器未返回第 {b['shot_no']} 镜结果")
        dlg = "" if norm_dm == "narration" else str(hit.get("dialogue") if hit.get("dialogue") is not None else b["dialogue"]).strip()
        try:
            llm_rec = int(round(float(hit.get("recommended_duration") or b["duration"])))
        except (TypeError, ValueError):
            llm_rec = 5
        fixed = enforce_h3_rules({
            "prompt": str(hit.get("prompt") or b["old_prompt"]).strip(),
            "video_prompt": str(hit.get("video_prompt") or b["old_video_prompt"]).strip(),
            "dialogue": dlg,
            "scene_zh": b["scene_zh"],
            "duration": max(llm_rec, int(round(float(b["duration"] or 5)))),
        }, ref_slots, rule_packs)
        out.append({
            "uid": b["uid"],
            "scene_zh": b["scene_zh"],
            "prompt": fixed["prompt"],
            "video_prompt": fixed["video_prompt"],
            "dialogue": fixed["dialogue"],
            "recommended_duration": max(3, min(10, recommend_duration(fixed["dialogue"], fixed["duration"]))),
            "warnings": fixed["warnings"],
        })
    return {"shots": out, "model": model_name}
