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

    shot_lines = []
    for idx, s in enumerate(shots):
        dur = s.get("duration") or 4
        prompt = (s.get("prompt") or "").strip() or "空镜头"
        shot_lines.append(f"第 {idx + 1} 镜（约 {dur} 秒）：{prompt}")

    system_msg = (
        "你是一位擅长短视频与绘本叙事的中文分镜编剧。"
        "请根据提供的故事主题、公共画风与逐镜画面描述，为每一镜撰写一句自然、口语化、有画面感的中文旁白解说词。\n"
        "要求：\n"
        "1. 严格按顺序输出与输入分镜数量完全一致的数组；\n"
        "2. 每镜解说词贴合对应秒数节奏（3~5 秒大约 10~24 个汉字），避免长难句；\n"
        "3. 全片连贯有起承转合，不要在解说词正文里写“第一镜”“旁白：”等编号或舞台指示；\n"
        "4. 只输出严格 JSON 对象，格式为：{\"narrations\": [\"第1镜解说\", \"第2镜解说\", ...]}。"
    )

    user_msg = (
        f"项目名称：{title or '未命名故事'}\n"
        f"旁白风格：{style or '绘本故事'}\n"
        f"公共画风与主角设定：{prefix or '无'}\n\n"
        f"分镜列表（共 {len(shots)} 镜）：\n" + "\n".join(shot_lines)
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
):
    """
    根据用户一句话故事创意，调用大模型一次性生成完整分镜剧本：
    标题、公共英文画风前缀、负提示词、每镜英文画面词、分镜动态动作词(video_prompt)、中文旁白、运镜与时长。
    当提供 ref_images 时自动启用「参考图优先（Reference-First）」模式：
    不在提示词中捏造人物外貌与穿搭，仅用 [Character 1] / [Character 2] 绑定空间站位与非对称动态姿态。
    """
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

    ref_slots = []
    for idx, r in enumerate((ref_images or [])[:5]):
        if not isinstance(r, dict):
            continue
        rname = str(r.get("name") or f"角色{idx + 1}").strip() or f"角色{idx + 1}"
        has_voice = bool(str(r.get("audioFilename") or r.get("audio_filename") or "").strip())
        ref_slots.append({
            "slot": idx + 1,
            "tag": f"[Character {idx + 1}]",
            "name": rname,
            "has_voice": has_voice,
        })

    narration_len_hint = (
        f"每镜约 {max(12, min(42, per_shot * 3))} 个汉字左右，贴合约 {per_shot} 秒阅读节奏"
        if target_dur > 0
        else ("12~28个汉字，贴合5秒视频节奏" if norm_mode == "video" else "10~26个汉字，贴合3~5秒阅读节奏")
    )

    if norm_dlg_mode == "dialogue_en":
        dlg_field_spec = (
            '      "dialogue": "该镜角色说出的地道英文原声台词（格式严格为 `[Character 1]: 英文台词` 或两人短促一问一答 `[Character 1]: 短句 | [Character 2]: 短句`；若某镜纯动作无台词可填 \\"\\"；单镜总词数严格控制在 6~15 个英文单词内，确保 5 秒内从容说完不断句）",\n'
            '      "narration": "与上方英文台词精准对应的地道中文译文字幕（若单镜两人对话可用 `老白：… / 小粉：…` 区分；纯动作无台词镜可留空或写简短环境字幕）",\n'
        )
        dlg_rules = (
            "【角色英文原声对白 + 中文字幕模式要求】\n"
            "1. 本片不使用画外音解说，全部采用剧中人物开口说英文原声台词（贴合角色原本性格口癖，例如老白严谨冷幽默、小粉美式街头口语 Yo Mr. White 等）！\n"
            "2. 凡是有角色开口说话的镜头，`prompt` 请采用侧面或斜前方的近中景/特写（`Medium waist-up two-shot` / `Medium close-up from a three-quarter side angle`），既让观众能看清人物侧脸/半侧脸的嘴部口型，又保证人物视线自然落在眼前的事物（如摊位食物）或对话同伴身上，严禁打破第四面墙盯看镜头（never look directly at the camera）！\n"
            "3. 有台词的镜头，必须在 `video_prompt` 中明确写出说话角色的张嘴交流神态与倾听者的闭嘴倾听微表情，且 `Audio:` 中只写纯物理环境音（严禁写 dialogue/speech 或 no speech）；若围绕固定摊位/台面/道具交谈，人物必须停步驻足在摊位旁（`standing right beside the stall`），运镜选 `static` 或 `zoom_in`，严禁边说边往前走过头把摊位甩在身后！\n"
            "4. 单镜 5 秒时长有限，优先一镜一人说一句核心台词（6~12 个英文单词），最多两人极短促接话（合计不超过 14 个词），确保从容说完不断句。\n"
        )
    elif norm_dlg_mode == "dialogue_zh":
        dlg_field_spec = (
            '      "dialogue": "该镜角色开口说出的自然中文口语台词（格式严格为 `[Character 1]: 中文台词` 或 `[Character 2]: 中文台词`；单镜控制在 8~20 个汉字以内，贴合 5 秒说话语速；纯动作镜可填 \\"\\"）",\n'
            '      "narration": "烧录在画面底部的对应中文字幕文案（与台词内容一致，不含 [Character N] 占位符）",\n'
        )
        dlg_rules = (
            "【角色中文原声对白模式要求】\n"
            "1. 本片采用角色亲自开口说中文对白，台词要符合角色性格与烟火气口语，优先一镜一人说 8~18 字以内；\n"
            "2. 凡是有台词的镜头，`prompt` 请采用侧面或斜前方的 `Medium waist-up shot` 或 `Medium close-up` 构图以便看清侧脸口型，人物视线自然看向前方事物或同伴（严禁盯看镜头）；`Audio:` 中只写纯物理环境音效。\n"
        )
    else:
        dlg_field_spec = (
            '      "dialogue": "",\n'
            f'      "narration": "对应的中文口语化旁白解说词（{narration_len_hint}，不要出现第几镜或括号舞台提示）",\n'
        )
        dlg_rules = ""

    if ref_slots:
        slot_desc = "；".join(
            f'{s["tag"]} 对应「{s["name"]}」{"（已绑定原声）" if s["has_voice"] else ""}'
            for s in ref_slots
        )
        ref_rules = (
            "【参考图优先（Reference-First）铁律 —— 极其重要！】\n"
            f"当前项目已挂载 {len(ref_slots)} 张角色参考图：{slot_desc}。\n"
            "1. 角色外貌、发型、五官、年龄、族裔和服装 100% 由参考图决定！`prefix` 只允许写纯视觉媒介、镜头质感、色调与光影（如 Cinematic live-action 35mm film look, warm morning sunlight, shallow depth of field, subtle film grain, no text），严禁在 `prefix` 或 `prompt` 里编造任何主角发型、胡子、眼镜、衣服（如 hoodie/jacket）等外貌词，避免与参考图冲突！\n"
            "2. 在每镜英文 `prompt`、`video_prompt` 与 `dialogue` 说话人标记中，提到上述参考角色时必须统一使用占位符 `[Character 1]`、`[Character 2]`（对应上方编号），并在多人或含路人/摊主的镜头里明确标注具体背景环境与左右方位（即使是特写镜头也要写明如 `blurred Beijing hutong gray brick wall in background`，严禁留白导致参考图原背景渗入！）；\n"
            "3. 严禁生成呆板站桩姿！绝对禁止写 `hands in pockets`、`standing side by side facing camera`；每镜 `prompt` 必须描写正在发生中的非对称自然动作与生动表情。\n"
            "4. 中文 `narration` 字幕里请自然使用角色的中文名字，绝对不要出现 `[Character 1]`。\n"
        )
    else:
        ref_rules = (
            "【人物动作与一致性要求】\n"
            "1. `prefix` 锁死全片统一画风、色调与核心主角外观设定，末尾带 no text；\n"
            "2. 严禁生成呆板罚站构图！避免写 `hands in pockets` 或呆看镜头；每镜 `prompt` 都要处于生动的动作进行态（mid-action pose）与自然眼神交互；\n"
            "3. 如果下方画风参考中包含与当前创意无关的旧动物/旧角色，必须彻底忽略旧角色，只保留绘画媒介与色调质感。\n"
        )

    audio_suffix_hint = (
        "no background music"
        if norm_dlg_mode != "narration"
        else "no speech, no music"
    )
    system_msg = (
        "你是一位精通 AI 角色参考生图（FLUX Kontext）与音画口型视频导演（MiniMax H3 / 万相 2.6）的资深分镜总监。\n"
        "请根据用户的创意主题，设计一套叙事连贯、姿态生动、动作错峰不僵硬的分镜脚本，并严格以 JSON 对象返回。\n"
        "输出格式：\n"
        "{\n"
        '  "title": "简短吸引人的中文项目标题（4~12字）",\n'
        '  "prefix": "英文全片纯画风/镜头光影基调前缀，末尾带 no text, no watermark",\n'
        '  "negative_prompt": "英文通用负提示词（包含 blurry, low quality, text, watermark, extra limbs, deformed hands, morphing 等）",\n'
        '  "shots": [\n'
        "    {\n"
        '      "prompt": "英文首帧/场景构图描述：包含景别(wide shot/medium shot/close-up)、明确的人物空间站位、进行中的非对称肢体动作与面部表情、具体背景建筑环境与光影细节（不要重复 prefix 画风词）",\n'
        f'      "video_prompt": "英文分时段动态与环境音脚本，格式示例：[0s-2s] [Character 1] turns and points at... while [Character 2] leans in smiling; [2s-4.5s] natural follow-through reaction and background motion. Audio: crisp environmental foley, {audio_suffix_hint}",\n'
        f"{dlg_field_spec}"
        '      "motion": "zoom_in | zoom_out | pan_left | pan_right | static",\n'
        f'      "duration": {per_shot}\n'
        "    }\n"
        "  ]\n"
        "}\n"
        f"{ref_rules}"
        f"{dlg_rules}"
        "通用要求：\n"
        f"1. `shots` 数组长度必须严格等于 {count}；\n"
        "2. `video_prompt` 严禁用 `Both men...` 或 `Both characters...` 让多个人物做镜像同步的木偶动作！必须拆开写各自错峰、自然的微动作与眼神互动，并附带一句简洁的 `Audio: ...` 物理环境音效描述；\n"
        "3. 镜头景别要有起承转合（全景定场 → 中景推进互动 → 近景细节/高潮 → 温暖收尾）；\n"
        "4. `duration` 为 4 到 8 之间的整数秒数（对白镜头推荐 5 秒）；`motion` 只能从 zoom_in、zoom_out、pan_left、pan_right、static 中选择；\n"
        "5. 只输出严格合法的 JSON 对象，不要输出任何额外解释。"
    )

    scope_line = (
        f"目标成片总时长：约 {target_dur} 秒（请编排 {count} 个分镜，使每镜约 {per_shot} 秒、所有镜头总时长接近 {target_dur} 秒）\n"
        if target_dur > 0
        else f"期望分镜数量：{count} 镜\n"
    )
    ref_line = (
        "已上传角色参考图槽位："
        + "，".join(f'{s["tag"]}={s["name"]}' for s in ref_slots)
        + "（请严格用对应 [Character N] 占位符调度角色动作，勿写外貌穿搭词）\n"
        if ref_slots
        else ""
    )
    dlg_mode_label = {
        "narration": "画外音旁白解说",
        "dialogue_en": "角色英文原声对白 + 底部中文字幕",
        "dialogue_zh": "角色中文原声对白 + 底部中文字幕",
    }[norm_dlg_mode]
    user_msg = (
        f"创意主题：{clean_idea}\n"
        f"{scope_line}"
        f"{ref_line}"
        f"生成模式：{'动态音画短片' if norm_mode == 'video' else '角色锁脸生图 + 动态视频'}\n"
        f"声音/台词模式：{dlg_mode_label}\n"
        f"台词/旁白基调：{narration_style or '绘本故事'}\n"
        f"画风参考（如有）：{style_hint or '请根据主题自动匹配最合适的 35mm 电影实拍、温暖插画或动画画风'}\n"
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
        shots.append({
            "prompt": str(item.get("prompt") or "").strip(),
            "video_prompt": str(item.get("video_prompt") or item.get("videoPrompt") or "").strip(),
            "dialogue": dlg_val,
            "dialogue_lang": dlg_lang if dlg_val else "",
            "narration": str(item.get("narration") or "").strip(),
            "motion": motion,
            "duration": dur,
        })

    if not shots:
        raise RuntimeError("大模型生成的分镜列表为空")

    default_neg = (
        "blurry, low quality, text, watermark, signature, extra limbs, deformed hands, bad anatomy, morphing"
        if ref_slots or norm_mode == "video"
        else "photorealistic, 3d render, blurry, low quality, distorted anatomy, text, watermark"
    )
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
    narr_text = "；".join(str(x).strip() for x in (narrations or []) if str(x).strip())[:500]
    system_msg = (
        "你是一位影视与绘本配乐总监，负责为 ACE-Step 1.5 AI 音乐生成模型撰写英文风格描述（tags）和建议 BPM。\n"
        "严格返回 JSON 对象：\n"
        '{"tags": "英文风格标签与乐器情绪描述（包含 instrumental, no vocals，例如: Warm acoustic guitar, gentle felt piano, soft glockenspiel bells, cozy healing storybook instrumental, no vocals）", "bpm": 92}\n'
        "要求：\n"
        "1. tags 必须使用英文，描述乐器、情绪、质感与节奏，并明确适合做视频旁白背景音乐（instrumental, no vocals, gentle, warm 等）；\n"
        "2. bpm 为 65~135 之间的整数；\n"
        "3. 只输出合法 JSON 对象。"
    )
    user_msg = (
        f"视频标题：{(title or '').strip() or '温馨短片'}\n"
        f"画面画风：{(prefix or '').strip()[:240]}\n"
        f"旁白摘录：{narr_text or '无'}\n"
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
