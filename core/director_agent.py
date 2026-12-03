#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Comfy Studio 内置「导演 Agent」（纯 Python 标准库 OpenAI-compatible Function Calling 循环）：
- 7 个工具：选演员 / 生成整集分镜 / 改戏 / 叠音效 / 渲染 / 合成 / 算力控制
- 分级确认护栏：批量 ≥2 镜或需冷启动唤醒云端 4090 时返回「一键开拍确认卡」而不直接提交显卡任务
- 不 import server.py：所有副作用通过注入的 ctx（AgentContext）完成，便于冒烟测试塞假实现

ctx 需要提供的方法（鸭子类型）：
    get_project(pid) / save_project(proj)
    list_actors() / list_sfx()
    mix_sfx(pid, shot_index0, sfx_id, mode, timestamps_ms, volume)
    render_shots(pid, shot_indices0, target, need_wake) -> {"job_id", "shot_uids"}
    compose(pid, burn_subtitles, transition_type, bgm_filename) -> {"compose_id"}
    gpu_status() / gpu_control(action) / gpu_estimate(n, target, need_wake) -> (min, rmb)
    generate_storyboard(idea, shot_count, dialogue_mode, visual_style, ref_images, mode, rule_packs=()) -> storyboard
    compile_shots(prefix, ref_images, shots, dialogue_mode, rule_packs=()) -> {"shots": [...]} （不可用时抛异常）
    add_message(pid, role, content, meta) / list_messages(pid) / update_message_meta(msg_id, meta)
"""

import json
import os
import re
import time
import urllib.error
import urllib.request
import uuid

from core.llm_client import _chat_endpoint, get_llm_config
from core.prompt_lib import get_prompts
from core.prompt_rules import enforce_h3_rules, recommend_duration

DIRECT_RE = re.compile(r"直接(?:开拍|跑|生成|出片|渲染|重拍)|开\s*4090\s*(?:跑|出|生成|拍)")
RESHOOT_RE = re.compile(r"重拍|重跑|重新生成|重新拍")
VALID_MOTIONS = ("zoom_in", "zoom_out", "pan_left", "pan_right", "static")
MAX_HISTORY = 16


def get_agent_llm_config():
    base = get_llm_config()
    return {
        "api_key": (os.environ.get("AGENT_API_KEY") or base["api_key"] or "").strip(),
        "base_url": (os.environ.get("AGENT_BASE_URL") or base["base_url"]).strip().rstrip("/"),
        "model": (os.environ.get("AGENT_MODEL") or base["model"] or "deepseek-chat").strip(),
    }


def default_tool_llm(messages, tools, timeout=120):
    cfg = get_agent_llm_config()
    if not cfg["api_key"]:
        raise RuntimeError("未配置 AGENT_API_KEY / DEEPSEEK_API_KEY，导演 Agent 无法工作")
    payload = {
        "model": cfg["model"],
        "messages": messages,
        "tools": tools,
        "tool_choice": "auto",
        "temperature": 0.3,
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
        raise RuntimeError(f"Agent 大模型 HTTP {e.code}：{e.read().decode('utf-8', 'replace')[:300]}") from e
    except Exception as e:  # noqa: BLE001
        raise RuntimeError(f"调用 Agent 大模型失败：{e}") from e
    choices = raw.get("choices") or []
    if not choices:
        raise RuntimeError("Agent 大模型返回为空")
    return choices[0].get("message") or {"role": "assistant", "content": ""}


def resolve_target_gpu(target_gpu, gpu_status):
    gs = gpu_status or {}
    tgt = str(target_gpu or "current").strip().lower()
    if tgt in ("autodl", "cloud", "4090"):
        return "autodl"
    if tgt in ("local", "3060"):
        return "local"
    return "autodl" if gs.get("activeTarget") == "autodl" and gs.get("powerState") == "online" else "local"


def evaluate_render_guard(shot_indices, target_gpu, gpu_status, user_text, confirmed=False,
                          auto_render_single=False):
    """
    分级确认护栏。返回 {"allowed", "need_wake", "target", "reason"}。
    放行条件（满足其一）：① confirmed；② 单镜快捷「改戏并重拍」且无需唤醒；
    ③ 仅 1 镜 + 当前显卡在线 + 原话含重拍动词；④ 原话明确「直接开拍 / 开 4090 跑」（即使需要唤醒）。
    """
    gs = gpu_status or {}
    n = len({int(i) for i in (shot_indices or [])})
    target = resolve_target_gpu(target_gpu, gs)
    need_wake = target == "autodl" and gs.get("powerState") != "online"
    text = user_text or ""
    if n == 0:
        return {"allowed": False, "need_wake": need_wake, "target": target, "reason": "没有指定镜头"}
    if confirmed:
        return {"allowed": True, "need_wake": need_wake, "target": target, "reason": "用户已确认"}
    if DIRECT_RE.search(text):
        return {"allowed": True, "need_wake": need_wake, "target": target, "reason": "用户原话明确直接开拍"}
    if auto_render_single and n == 1 and not need_wake:
        return {"allowed": True, "need_wake": False, "target": target, "reason": "单镜快捷改戏并重拍"}
    if n == 1 and not need_wake and RESHOOT_RE.search(text):
        return {"allowed": True, "need_wake": False, "target": target, "reason": "单镜重拍且显卡在线"}
    if need_wake:
        reason = "需要开机唤醒处于关机状态的云端 4090（按小时计费）"
    elif n >= 2:
        reason = f"批量渲染 {n} 个镜头"
    else:
        reason = "未明确下达重拍指令"
    return {"allowed": False, "need_wake": need_wake, "target": target, "reason": reason}


def _fn(name, desc, props, required=None):
    return {
        "type": "function",
        "function": {
            "name": name,
            "description": desc,
            "parameters": {"type": "object", "properties": props, "required": required or []},
        },
    }


SHOT_FIELDS = {
    "scene_zh": {"type": "string", "description": "中文画面与动作描述（40~90 字）"},
    "dialogue": {"type": "string", "description": "结构化对白：[Character A] -> [Character B]: text，多轮用 | 分隔；清空台词传空字符串"},
    "narration": {"type": "string", "description": "中文字幕 / 旁白"},
    "duration": {"type": "integer", "description": "秒数 3~10"},
    "motion": {"type": "string", "enum": list(VALID_MOTIONS)},
    "prompt": {"type": "string", "description": "可选：直接给出符合 H3 铁律的英文首帧构图"},
    "video_prompt": {"type": "string", "description": "可选：直接给出英文分时段动作 + Audio 物理音效"},
}

TOOLS = [
    _fn("select_project_actors", "从全局演员库挂载演员到当前项目（最终演员表 = actor_ids，最多 5 位）。",
        {"actor_ids": {"type": "array", "items": {"type": "string"}}}, ["actor_ids"]),
    _fn("generate_storyboard_script", "按创意重新生成整集分镜（会覆盖当前全部镜头）。",
        {"idea": {"type": "string"}, "shot_count": {"type": "integer", "default": 6},
         "dialogue_mode": {"type": "string", "enum": ["narration", "dialogue_en", "dialogue_zh"]},
         "visual_style": {"type": "string"}}, ["idea"]),
    _fn("revise_shots", "核心改戏工具：修改指定镜号（从 1 开始）的中文画面 / 对白 / 字幕 / 秒数 / 运镜，"
        "工具内部会按 H3 铁律自动同步英文提示词；也可新增或删除镜头。",
        {"updates": {"type": "array", "items": {"type": "object", "properties": dict(
            {"shot_index": {"type": "integer", "description": "镜号，从 1 开始"}}, **SHOT_FIELDS),
            "required": ["shot_index"]}},
         "add_shots": {"type": "array", "items": {"type": "object", "properties": dict(
             {"after_index": {"type": "integer", "description": "插在第几镜之后，省略则追加到末尾"}}, **SHOT_FIELDS)}},
         "delete_shot_indices": {"type": "array", "items": {"type": "integer"}}}),
    _fn("mix_shot_sfx", "给指定镜头（已生成视频）叠加音效库里的音效，默认自动避让台词。",
        {"shot_index": {"type": "integer", "description": "镜号，从 1 开始"},
         "sfx_id": {"type": "string"},
         "mode": {"type": "string", "enum": ["auto_avoid_speech", "timestamps"], "default": "auto_avoid_speech"},
         "timestamps_ms": {"type": "array", "items": {"type": "integer"}},
         "volume": {"type": "number", "default": 1.55}}, ["shot_index", "sfx_id"]),
    _fn("render_shots", "提交显卡渲染（生成 / 重拍视频）。批量 ≥2 镜或需唤醒关机中的云端 4090 时会返回待用户确认的开拍卡。",
        {"shot_indices": {"type": "array", "items": {"type": "integer"}, "description": "镜号列表，从 1 开始"},
         "target_gpu": {"type": "string", "enum": ["current", "local", "autodl"], "default": "current"},
         "reason": {"type": "string"}}, ["shot_indices"]),
    _fn("compose_final_video", "把已生成的镜头合成最终成片。",
        {"burn_subtitles": {"type": "boolean", "default": True},
         "transition_type": {"type": "string", "default": "fastfade"},
         "bgm_filename": {"type": "string", "default": ""}}),
    _fn("control_gpu", "查询或切换算力：status / switch_local / switch_autodl / shutdown（关停云端 4090）。",
        {"action": {"type": "string", "enum": ["status", "switch_local", "switch_autodl", "shutdown"]}}, ["action"]),
]

TOOL_LABELS = {
    "select_project_actors": "正在挂载演员…",
    "generate_storyboard_script": "正在编排整集分镜…",
    "revise_shots": "正在改戏并同步英文提示词…",
    "mix_shot_sfx": "正在混入音效…",
    "render_shots": "正在提交显卡渲染…",
    "compose_final_video": "正在合成成片…",
    "control_gpu": "正在操作算力…",
}


def _shot_no(i):
    return f"#{int(i):02d}"


def _gpu_label(target):
    return "云端 RTX 4090" if target == "autodl" else "本地 RTX 3060"


class ToolError(Exception):
    pass


class DirectorAgent:
    TOOLS = TOOLS

    def __init__(self, ctx, llm_call=None, max_rounds=5):
        self.ctx = ctx
        self.llm_call = llm_call or default_tool_llm
        self.max_rounds = max_rounds

    # -------------------- 上下文快照 --------------------

    def build_system_prompt(self, project_id, focus_shot_index=None):
        proj = self.ctx.get_project(project_id) or {}
        gs = self.ctx.gpu_status() or {}
        actors = self.ctx.list_actors() or []
        sfx = self.ctx.list_sfx() or []
        refs = proj.get("ref_images") or []
        ps = get_prompts()
        g = ps.get("agent.gpu")
        ln = ps.get("agent.lines")
        if gs.get("activeTarget") == "autodl" and gs.get("powerState") == "online":
            gpu_line = g["cloud_online"]
        elif gs.get("powerState") == "booting":
            gpu_line = g["cloud_booting"]
        else:
            gpu_line = ps.t("agent.gpu.local",
                            cloud=g["cloud_idle_online"] if gs.get("powerState") == "online" else g["cloud_off"])
        actor_lines = [
            ps.t("agent.lines.actor", id=a.get("id"), name=a.get("name"),
                 voice=ln["actor_voice"] if a.get("hasVoice") else ln["actor_no_voice"], persona=a.get("persona") or "")
            for a in actors
        ] or [ln["no_actors"]]
        sfx_lines = [
            ps.t("agent.lines.sfx", id=s.get("id"), name=s.get("name"), duration=f"{s.get('duration', 0):.2f}")
            for s in sfx
        ] or [ln["no_sfx"]]
        ref_lines = [
            ps.t("agent.lines.ref", n=i + 1, name=r.get("name"),
                 voice=ln["ref_voice"] if r.get("audioFilename") else "",
                 persona=ps.t("agent.lines.ref_persona", persona=r["persona"]) if r.get("persona") else "")
            for i, r in enumerate(refs)
        ] or [ln["no_refs"]]
        shot_lines = []
        for i, s in enumerate(proj.get("shots") or []):
            shot_lines.append(ps.t(
                "agent.lines.shot",
                shot_no=_shot_no(i + 1), uid=s.get("uid"), duration=s.get("duration") or 5,
                motion=s.get("motion") or "",
                status=s.get("videoStatus") or ("ready" if s.get("videoFilename") else "idle"),
                video_duration=ps.t("agent.lines.shot_video_duration", sec=s.get("videoDuration"))
                if s.get("videoDuration") else "",
                sfx=ps.t("agent.lines.shot_sfx", name=s["sfxMix"].get("sfxName", ""))
                if isinstance(s.get("sfxMix"), dict) else "",
                scene=(s.get("sceneZh") or "").strip() or ln["no_scene"] + (s.get("prompt") or "")[:80],
                dialogue=(s.get("dialogue") or "").strip() or ln["none"],
                narration=(s.get("narration") or "").strip() or ln["none"],
            ))
        return ps.t(
            "agent.system",
            id=proj.get("id"), title=proj.get("title"), width=proj.get("width"), height=proj.get("height"),
            mode=proj.get("mode"), dialogue_mode=proj.get("dialogue_mode"), gpu=gpu_line,
            refs="\n".join(ref_lines), actors="\n".join(actor_lines), sfx="\n".join(sfx_lines),
            shot_count=len(proj.get("shots") or []), shots="\n".join(shot_lines) or ln["no_shots"],
            focus=ps.t("agent.focus", shot_no=_shot_no(focus_shot_index)) if focus_shot_index else "",
        )

    # -------------------- 对话主循环 --------------------

    def _history_messages(self, project_id):
        rows = [m for m in (self.ctx.list_messages(project_id) or []) if m.get("role") in ("user", "assistant")]
        out = []
        for m in rows[-MAX_HISTORY:]:
            content = m.get("content") or ""
            tools = (m.get("meta") or {}).get("tools_brief")
            if m["role"] == "assistant" and tools:
                content = f"{content}\n（已执行：{tools}）"
            out.append({"role": m["role"], "content": content})
        return out

    def run(self, project_id, user_text, focus_shot_index=None, auto_render_single=False, emit=None):
        emit = emit or (lambda ev, data: None)
        text = (user_text or "").strip()
        if not text:
            raise ValueError("请输入导演指令")
        if not self.ctx.get_project(project_id):
            raise LookupError("找不到该项目")
        history = self._history_messages(project_id)
        self.ctx.add_message(project_id, "user", text, {
            "focus_shot_index": focus_shot_index, "auto_render_single": bool(auto_render_single),
        })
        prefix = f"【当前聚焦镜头：第 {_shot_no(focus_shot_index)} 镜】" if focus_shot_index else ""
        if auto_render_single and focus_shot_index:
            prefix += "（用户点击了「改戏并重拍」：改完后请调用 render_shots 重拍这一镜）"
        messages = [{"role": "system", "content": self.build_system_prompt(project_id, focus_shot_index)}]
        messages += history
        messages.append({"role": "user", "content": f"{prefix}{text}"})

        state = {
            "user_text": text, "focus": focus_shot_index, "auto_render_single": bool(auto_render_single),
            "project_updated": False, "job_ids": [], "compose_ids": [], "pending": [], "summaries": [],
            "render_called": False,
        }
        reply = ""
        for _round in range(self.max_rounds):
            msg = self.llm_call(messages, self.TOOLS) or {}
            calls = msg.get("tool_calls") or []
            if not calls:
                reply = (msg.get("content") or "").strip()
                break
            messages.append({"role": "assistant", "content": msg.get("content") or "", "tool_calls": calls})
            for call in calls:
                fn = (call.get("function") or {})
                name = fn.get("name") or ""
                try:
                    args = json.loads(fn.get("arguments") or "{}")
                except (TypeError, ValueError):
                    args = {}
                result = self._run_tool(project_id, name, args, state, emit)
                messages.append({
                    "role": "tool",
                    "tool_call_id": call.get("id") or f"call_{uuid.uuid4().hex[:6]}",
                    "content": json.dumps(result, ensure_ascii=False)[:4000],
                })
        else:
            reply = reply or "已执行完本轮操作。"

        if state["auto_render_single"] and focus_shot_index and not state["render_called"]:
            self._run_tool(project_id, "render_shots", {"shot_indices": [focus_shot_index]}, state, emit)

        if not reply:
            reply = "；".join(s["label"] for s in state["summaries"]) or "收到。"
        brief = "；".join(s["label"] for s in state["summaries"])
        saved = self.ctx.add_message(project_id, "assistant", reply, {
            "tools_brief": brief,
            "job_ids": state["job_ids"],
            "compose_ids": state["compose_ids"],
        })
        emit("assistant_message", {"message": saved, "project_updated": state["project_updated"]})
        return {
            "reply": reply,
            "project_updated": state["project_updated"],
            "job_ids": state["job_ids"],
            "compose_ids": state["compose_ids"],
            "pending_actions": state["pending"],
            "summaries": state["summaries"],
        }

    def _run_tool(self, project_id, name, args, state, emit):
        label = TOOL_LABELS.get(name, f"正在执行 {name}…")
        if name == "revise_shots":
            idxs = [u.get("shot_index") for u in (args.get("updates") or []) if isinstance(u, dict)]
            if idxs:
                label = f"正在修改第 {'、'.join(_shot_no(i) for i in idxs if i)} 镜…"
        emit("tool_start", {"tool": name, "label": label})
        handler = getattr(self, f"_tool_{name}", None)
        try:
            if handler is None:
                raise ToolError(f"未知工具：{name}")
            result = handler(project_id, args or {}, state)
            ok = not result.get("error")
        except (ToolError, ValueError, LookupError, FileNotFoundError) as e:
            result, ok = {"error": str(e)}, False
        except Exception as e:  # noqa: BLE001
            result, ok = {"error": f"{type(e).__name__}: {e}"}, False
        summary_label = result.pop("_label", None) or (f"⚠️ {name} 失败：{result.get('error')}" if not ok else name)
        meta = {"tool": name, "ok": ok, "label": summary_label}
        for k in ("job_id", "shot_uids", "compose_id", "project_updated", "pending_action"):
            if result.get(k) is not None:
                meta[k] = result[k]
        saved = self.ctx.add_message(project_id, "tool_summary", summary_label, meta)
        state["summaries"].append({"tool": name, "ok": ok, "label": summary_label})
        done = dict(meta)
        done["message"] = saved
        emit("tool_done", done)
        if result.get("pending_action"):
            emit("pending_action", {"action": result["pending_action"], "message_id": saved.get("id")})
        return result

    # -------------------- 工具实现 --------------------

    def _project(self, project_id):
        proj = self.ctx.get_project(project_id)
        if not proj:
            raise LookupError("找不到该项目")
        return proj

    @staticmethod
    def _idx0(proj, shot_index):
        shots = proj.get("shots") or []
        try:
            i = int(shot_index)
        except (TypeError, ValueError) as e:
            raise ToolError(f"镜号不合法：{shot_index}") from e
        if not 1 <= i <= len(shots):
            raise ToolError(f"镜号 {i} 超出范围（共 {len(shots)} 镜）")
        return i - 1

    def _tool_select_project_actors(self, project_id, args, state):
        proj = self._project(project_id)
        ids = [str(x) for x in (args.get("actor_ids") or []) if str(x).strip()]
        by_id = {a["id"]: a for a in (self.ctx.list_actors() or [])}
        by_img = {a.get("imageFilename"): a["id"] for a in by_id.values() if a.get("imageFilename")}
        missing = [i for i in ids if i not in by_id]
        if missing:
            raise ToolError(f"演员库里没有：{'、'.join(missing)}")
        cur = list(proj.get("ref_images") or [])
        kept = []
        for r in cur:
            eff_aid = r.get("actorId") or by_img.get(r.get("filename"))
            if not eff_aid:
                kept.append(r)
            elif eff_aid in ids:
                nr = dict(r)
                nr["actorId"] = eff_aid
                if not nr.get("persona") and by_id.get(eff_aid, {}).get("persona"):
                    nr["persona"] = by_id[eff_aid]["persona"]
                kept.append(nr)
        have = {r.get("actorId") for r in kept}
        for aid in ids:
            if aid in have:
                continue
            a = by_id[aid]
            if not a.get("imageFilename"):
                raise ToolError(f"演员「{a.get('name')}」没有定妆照，无法挂载")
            kept.append({
                "id": f"ref_{aid}_{uuid.uuid4().hex[:6]}",
                "name": a.get("name"),
                "filename": a.get("imageFilename"),
                "audioFilename": a.get("audioFilename") if a.get("hasVoice") else "",
                "audioDuration": (a.get("audioDuration") or 0) if a.get("hasVoice") else 0,
                "actorId": aid,
                "persona": a.get("persona") or "",
            })
        if len(kept) > 5:
            raise ToolError("一个项目最多挂载 5 位角色")
        old_pos = {r.get("id"): i for i, r in enumerate(cur)}
        slot_changed = any(old_pos.get(r.get("id"), i) != i for i, r in enumerate(kept))
        proj["ref_images"] = kept
        if any(r.get("audioFilename") for r in kept) and proj.get("dialogue_mode") == "narration":
            proj["dialogue_mode"] = "dialogue_en"
        self.ctx.save_project(proj)
        state["project_updated"] = True
        names = "、".join(f"[Character {i + 1}]={r.get('name')}" for i, r in enumerate(kept))
        return {"ok": True, "cast": names, "project_updated": True, "slot_changed": slot_changed,
                "_label": f"🎭 已挂载演员：{'、'.join(r.get('name') for r in kept) or '无'}"}

    def _tool_generate_storyboard_script(self, project_id, args, state):
        proj = self._project(project_id)
        idea = str(args.get("idea") or "").strip()
        if not idea:
            raise ToolError("idea 不能为空")
        try:
            count = max(2, min(30, int(args.get("shot_count") or 6)))
        except (TypeError, ValueError):
            count = 6
        dm = args.get("dialogue_mode") or proj.get("dialogue_mode") or "dialogue_en"
        sb = self.ctx.generate_storyboard(idea, count, dm, args.get("visual_style") or proj.get("prefix") or "",
                                          proj.get("ref_images") or [], proj.get("mode") or "video",
                                          rule_packs=tuple(proj.get("rule_packs") or ()))
        shots = []
        for i, s in enumerate(sb.get("shots") or []):
            shots.append({
                "uid": f"shot_{int(time.time() * 1000) % 10_000_000}_{i + 1}",
                "sceneZh": s.get("scene_zh") or "",
                "prompt": s.get("prompt") or "",
                "videoPrompt": s.get("video_prompt") or "",
                "dialogue": s.get("dialogue") or "",
                "dialogueLang": s.get("dialogue_lang") or "",
                "narration": s.get("narration") or "",
                "motion": s.get("motion") or "zoom_in",
                "duration": s.get("duration") or 5,
                "promptDirty": False,
                "status": "idle", "videoStatus": "idle",
            })
        if not shots:
            raise ToolError("大模型没有返回有效分镜")
        proj.update({
            "title": sb.get("title") or proj.get("title"),
            "prefix": sb.get("prefix") or proj.get("prefix"),
            "negative_prompt": sb.get("negative_prompt") or proj.get("negative_prompt"),
            "dialogue_mode": dm,
            "shots": shots,
        })
        self.ctx.save_project(proj)
        state["project_updated"] = True
        return {"ok": True, "shot_count": len(shots), "title": proj["title"], "project_updated": True,
                "_label": f"📝 已生成「{proj['title']}」{len(shots)} 镜分镜"}

    def _compile_into(self, proj, targets, explicit_uids):
        """targets: 需要同步英文的镜头 dict 列表；explicit_uids: Agent 直接给了英文的镜头（仅做确定性净化）。"""
        refs = proj.get("ref_images") or []
        ref_slots = [{"slot": i + 1, "name": r.get("name")} for i, r in enumerate(refs)]
        packs = tuple(proj.get("rule_packs") or ())
        to_compile = [(0, s) for s in targets if s.get("uid") not in explicit_uids]
        for s in targets:
            if s.get("uid") in explicit_uids:
                fixed = enforce_h3_rules({
                    "prompt": s.get("prompt"), "video_prompt": s.get("videoPrompt"), "dialogue": s.get("dialogue"),
                    "scene_zh": s.get("sceneZh"), "duration": s.get("duration") or 5,
                }, ref_slots, packs)
                s.update({"prompt": fixed["prompt"], "videoPrompt": fixed["video_prompt"],
                          "dialogue": fixed["dialogue"], "duration": fixed["duration"], "promptDirty": False})
        if not to_compile:
            return []
        dm = proj.get("dialogue_mode") or "dialogue_en"
        if dm == "narration" and any((s.get("dialogue") or "").strip() for _i, s in to_compile):
            dm = "dialogue_en"
        try:
            res = self.ctx.compile_shots(proj.get("prefix") or "", refs, [
                {"uid": s.get("uid"), "scene_zh": s.get("sceneZh") or "", "dialogue": s.get("dialogue") or "",
                 "narration": s.get("narration") or "", "duration": s.get("duration") or 5,
                 "motion": s.get("motion") or "", "prompt": s.get("prompt") or "",
                 "video_prompt": s.get("videoPrompt") or ""}
                for _i, s in to_compile
            ], dm, rule_packs=packs)
        except Exception as e:  # noqa: BLE001
            for _i, s in to_compile:
                s["promptDirty"] = True
                s["duration"] = recommend_duration(s.get("dialogue"), s.get("duration") or 5)
            return [f"英文提示词暂未同步（{e}），生成前会自动重编译"]
        by_uid = {c["uid"]: c for c in res.get("shots") or []}
        warns = []
        for _i, s in to_compile:
            c = by_uid.get(s.get("uid"))
            if not c:
                s["promptDirty"] = True
                continue
            fixed = enforce_h3_rules({
                "prompt": c["prompt"], "video_prompt": c["video_prompt"], "dialogue": c["dialogue"],
                "scene_zh": s.get("sceneZh") or "",
                "duration": max(int(s.get("duration") or 5), int(c.get("recommended_duration") or 5)),
            }, ref_slots, packs)
            s.update({
                "prompt": fixed["prompt"], "videoPrompt": fixed["video_prompt"], "dialogue": fixed["dialogue"],
                "duration": fixed["duration"], "promptDirty": False,
            })
            warns += c.get("warnings") or []
        return warns

    @staticmethod
    def _apply_fields(shot, data):
        changed = []
        mapping = {"scene_zh": "sceneZh", "dialogue": "dialogue", "narration": "narration",
                   "duration": "duration", "motion": "motion", "prompt": "prompt", "video_prompt": "videoPrompt"}
        for src, dst in mapping.items():
            if src not in data or data[src] is None:
                continue
            val = data[src]
            if src == "duration":
                try:
                    val = max(3, min(10, int(round(float(val)))))
                except (TypeError, ValueError):
                    continue
            if src == "motion" and val not in VALID_MOTIONS:
                continue
            if src == "narration" and val != shot.get("narration"):
                shot["ttsFilename"] = ""
                shot["ttsDuration"] = 0
            if shot.get(dst) != val:
                changed.append(src)
            shot[dst] = val
        return changed

    def _tool_revise_shots(self, project_id, args, state):
        proj = self._project(project_id)
        shots = [dict(x) for x in (proj.get("shots") or [])]
        targets = []
        explicit_uids = set()
        labels = []
        for u in args.get("updates") or []:
            if not isinstance(u, dict):
                continue
            i0 = self._idx0(proj, u.get("shot_index"))
            s = shots[i0]
            old_dur = s.get("duration") or 5
            changed = self._apply_fields(s, u)
            if not changed:
                continue
            if "prompt" in changed or "video_prompt" in changed:
                explicit_uids.add(s.get("uid"))
            if {"scene_zh", "dialogue", "prompt", "video_prompt", "duration"} & set(changed) and s not in targets:
                targets.append(s)
            labels.append((i0, old_dur, s))
        delete_uids = {shots[self._idx0(proj, d)].get("uid") for d in (args.get("delete_shot_indices") or [])}
        positional, appended = [], []
        for k, a in enumerate(args.get("add_shots") or []):
            if not isinstance(a, dict):
                continue
            ns = {"uid": f"shot_ag{uuid.uuid4().hex[:6]}", "prompt": "", "videoPrompt": "", "dialogue": "",
                  "narration": "", "motion": "zoom_in", "duration": 5, "sceneZh": "", "status": "idle",
                  "videoStatus": "idle", "promptDirty": True}
            if {"prompt", "video_prompt"} & set(self._apply_fields(ns, a)):
                explicit_uids.add(ns["uid"])
            try:
                after = int(a.get("after_index")) if a.get("after_index") is not None else None
            except (TypeError, ValueError):
                after = None
            (positional if after is not None else appended).append((after, k, ns))
        # 同一插入点按原顺序排列：倒序插入
        for after, _k, ns in sorted(positional, key=lambda x: (-x[0], -x[1])):
            shots.insert(max(0, min(len(shots), after)), ns)
        for _a, _k, ns in appended:
            shots.append(ns)
        added = [ns for _a, _k, ns in positional + appended]
        if not labels and not added and not delete_uids:
            raise ToolError("没有需要修改的内容")
        targets += added
        warns = self._compile_into(proj, targets, explicit_uids)
        proj["shots"] = [x for x in shots if x.get("uid") not in delete_uids]
        self.ctx.save_project(proj)
        state["project_updated"] = True
        parts = []
        for i0, old_dur, s in labels:
            dur_txt = f" ({old_dur}s→{s.get('duration')}s)" if s.get("duration") != old_dur else ""
            parts.append(f"{_shot_no(i0 + 1)}{dur_txt}")
        label = ("✅ 已修改 " + "、".join(parts) + " 镜") if parts else "✅ 已调整分镜"
        if added:
            label += f"，新增 {len(added)} 镜"
        if delete_uids:
            label += f"，删除 {len(delete_uids)} 镜"
        target_uids = {t.get("uid") for t in targets}
        brief = [
            {"shot_no": i + 1, "duration": x.get("duration"), "scene_zh": x.get("sceneZh"),
             "dialogue": x.get("dialogue"), "prompt_synced": not x.get("promptDirty")}
            for i, x in enumerate(proj["shots"]) if x.get("uid") in target_uids
        ]
        return {"ok": True, "updated": brief, "warnings": warns, "project_updated": True, "_label": label}

    def _tool_mix_shot_sfx(self, project_id, args, state):
        proj = self._project(project_id)
        i0 = self._idx0(proj, args.get("shot_index"))
        sfx_id = str(args.get("sfx_id") or "").strip()
        res = self.ctx.mix_sfx(project_id, i0, sfx_id, args.get("mode") or "auto_avoid_speech",
                               args.get("timestamps_ms"), args.get("volume"))
        state["project_updated"] = True
        return {"ok": True, "timestamps_ms": res.get("timestamps_ms"), "project_updated": True,
                "shot_uids": [res.get("shot_uid")],
                "_label": f"🔔 已为 {_shot_no(i0 + 1)} 镜混入「{res.get('sfx_name') or sfx_id}」音效"}

    def _tool_render_shots(self, project_id, args, state, confirmed=False):
        state["render_called"] = True
        proj = self._project(project_id)
        raw = args.get("shot_indices") or []
        if isinstance(raw, int):
            raw = [raw]
        idxs = []
        for i in raw:
            i0 = self._idx0(proj, i)
            if i0 + 1 not in idxs:
                idxs.append(i0 + 1)
        if not idxs:
            raise ToolError("请指定要渲染的镜号")
        gs = self.ctx.gpu_status() or {}
        guard = evaluate_render_guard(idxs, args.get("target_gpu") or "current", gs, state.get("user_text", ""),
                                      confirmed=confirmed, auto_render_single=state.get("auto_render_single"))
        if not guard["allowed"]:
            minutes, rmb = self.ctx.gpu_estimate(len(idxs), guard["target"], guard["need_wake"])
            res_txt = "1344×768 高清" if guard["target"] == "autodl" else "480p"
            summary = (
                f"{'唤醒云端 RTX 4090 并' if guard['need_wake'] else '使用' + _gpu_label(guard['target'])}"
                f"渲染 {len(idxs)} 个 {res_txt} 镜头（{'、'.join(_shot_no(i) for i in idxs)}）"
            )
            action = {
                "id": f"act_{uuid.uuid4().hex[:10]}",
                "type": "confirm_render",
                "shot_indices": idxs,
                "target_gpu": guard["target"],
                "need_wake_cloud": guard["need_wake"],
                "est_minutes": minutes,
                "est_cost_rmb": rmb,
                "summary": summary,
                "reason": guard["reason"],
            }
            state["pending"].append(action)
            return {"status": "pending_confirmation", "pending_action": action,
                    "note": "已生成开拍确认卡，等待用户点击「确认开拍」，不要重复调用 render_shots",
                    "_label": f"🧾 待确认：{summary}"}
        res = self.ctx.render_shots(project_id, [i - 1 for i in idxs], guard["target"], guard["need_wake"])
        state["job_ids"].append(res["job_id"])
        state["project_updated"] = True
        return {"ok": True, "job_id": res["job_id"], "queued_shots": idxs, "shot_uids": res.get("shot_uids"),
                "project_updated": True,
                "_label": f"🎬 已提交 {'、'.join(_shot_no(i) for i in idxs)} 镜渲染（{_gpu_label(guard['target'])}"
                          f"{'，正在唤醒' if guard['need_wake'] else ''}）"}

    def _tool_compose_final_video(self, project_id, args, state):
        self._project(project_id)
        res = self.ctx.compose(project_id, bool(args.get("burn_subtitles", True)),
                               args.get("transition_type") or "fastfade", args.get("bgm_filename") or "")
        state["compose_ids"].append(res["compose_id"])
        return {"ok": True, "compose_id": res["compose_id"], "_label": "🎞️ 已提交成片合成"}

    def _tool_control_gpu(self, project_id, args, state):  # noqa: ARG002
        action = str(args.get("action") or "status")
        gs = self.ctx.gpu_status() or {}
        if action == "switch_autodl" and gs.get("powerState") != "online" and not DIRECT_RE.search(state.get("user_text", "")) \
                and not state.get("confirmed_wake"):
            minutes, rmb = self.ctx.gpu_estimate(0, "autodl", True)
            act = {"id": f"act_{uuid.uuid4().hex[:10]}", "type": "confirm_wake", "shot_indices": [],
                   "target_gpu": "autodl", "need_wake_cloud": True, "est_minutes": max(1, minutes),
                   "est_cost_rmb": round(rmb, 2), "summary": "唤醒云端 RTX 4090（开机后按小时计费，空闲自动关机）"}
            state["pending"].append(act)
            return {"status": "pending_confirmation", "pending_action": act, "_label": "🧾 待确认：唤醒云端 4090"}
        res = self.ctx.gpu_control(action)
        labels = {"status": "📡 已查询算力状态", "switch_local": "🏠 已切回本地 3060",
                  "switch_autodl": "⚡ 正在切换 / 唤醒云端 4090", "shutdown": "🔌 已关停云端 4090"}
        return {"ok": True, "gpu": {k: res.get(k) for k in ("activeTarget", "powerState", "idleRemainingSec")},
                "_label": labels.get(action, action)}

    # -------------------- 确认卡执行 --------------------

    def execute_pending_action(self, project_id, action, emit=None):
        emit = emit or (lambda ev, data: None)
        state = {"user_text": "", "auto_render_single": False, "project_updated": False, "job_ids": [],
                 "compose_ids": [], "pending": [], "summaries": [], "render_called": False, "confirmed_wake": True}
        atype = (action or {}).get("type")
        if atype == "confirm_render":
            emit("tool_start", {"tool": "render_shots", "label": TOOL_LABELS["render_shots"]})
            result = self._tool_render_shots(project_id, {
                "shot_indices": action.get("shot_indices") or [], "target_gpu": action.get("target_gpu") or "current",
            }, state, confirmed=True)
            label = result.pop("_label", "🎬 已提交渲染")
            meta = {"tool": "render_shots", "ok": True, "label": label, "job_id": result.get("job_id"),
                    "shot_uids": result.get("shot_uids"), "project_updated": True}
            saved = self.ctx.add_message(project_id, "tool_summary", label, meta)
            emit("tool_done", dict(meta, message=saved))
            return result
        if atype == "confirm_wake":
            res = self.ctx.gpu_control("switch_autodl")
            label = "⚡ 已开始唤醒云端 4090"
            saved = self.ctx.add_message(project_id, "tool_summary", label, {"tool": "control_gpu", "ok": True, "label": label})
            emit("tool_done", {"tool": "control_gpu", "ok": True, "label": label, "message": saved})
            return {"ok": True, "gpu": {k: res.get(k) for k in ("activeTarget", "powerState")}}
        raise ValueError("不支持的确认动作")
