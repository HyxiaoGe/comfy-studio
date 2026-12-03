#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""中文分镜 → 英文提示词的编译钩子，以及项目规则包解析。"""
import os

from core.llm_client import compile_shots_prompts, is_llm_configured
from core.prompt_lib import PromptError, normalize_packs
from studio.state import get_store


def load_fake_llm():
    """仅供冒烟测试：AGENT_FAKE_LLM=<module> 时加载假 LLM 桩（生产环境不设置该变量）。"""
    mod_name = (os.environ.get("AGENT_FAKE_LLM") or "").strip()
    if not mod_name:
        return None
    try:
        import importlib
        return importlib.import_module(mod_name)
    except Exception:  # noqa: BLE001
        return None


def compiler_available():
    return is_llm_configured() or load_fake_llm() is not None


def project_rule_packs(project_id=None, proj=None):
    """项目启用的提示词规则包（prompts/packs/*.toml）。不存在的规则包会被忽略并打印警告，不阻断出片。"""
    if proj is None and project_id:
        proj = get_store().get_project(project_id)
    packs = []
    for p in (proj or {}).get("rule_packs") or []:
        try:
            packs.extend(normalize_packs([p]))
        except PromptError as e:
            print(f"[prompts] 项目 {(proj or {}).get('id')} 引用的规则包无效，已忽略：{e}")
    return tuple(packs)


def run_compile_shots(prefix, ref_images, shots, dialogue_mode="dialogue_en", mode="compile", rule_packs=()):
    fake = load_fake_llm()
    llm_call = getattr(fake, "compile_llm", None) if fake else None
    return compile_shots_prompts(prefix, ref_images, shots, dialogue_mode=dialogue_mode,
                                 llm_call=llm_call, mode=mode, rule_packs=rule_packs)


def apply_compiled_to_project(project_id, compiled):
    """把编译结果写回项目镜头：英文提示词同步、promptDirty=False、秒数取 max。"""
    if not project_id:
        return
    st = get_store()
    proj = st.get_project(project_id)
    if not proj:
        return
    by_uid = {s.get("uid"): s for s in (proj.get("shots") or []) if isinstance(s, dict)}
    for c in compiled:
        cur = by_uid.get(c.get("uid"))
        if not cur:
            continue
        try:
            dur = max(float(cur.get("duration") or 0), float(c.get("recommended_duration") or 0))
        except (TypeError, ValueError):
            dur = cur.get("duration") or 5
        fields = {
            "prompt": c.get("prompt") or "",
            "videoPrompt": c.get("video_prompt") or "",
            "dialogue": c.get("dialogue") or "",
            "duration": int(dur) if float(dur).is_integer() else dur,
            "promptDirty": False,
        }
        if c.get("scene_zh"):
            fields["sceneZh"] = c["scene_zh"]
        st.patch_project_shot(project_id, c["uid"], fields)


def compile_dirty_shots(shots, prefix, ref_images, dialogue_mode, project_id=""):
    """
    自动编译钩子：对 prompt_dirty 的镜头先调编译器同步英文提示词。
    shots 为 /api/generate-video 风格的 dict（prompt / video_prompt / dialogue / scene_zh / duration / uid）。
    返回 (new_shots, compiled_list)。编译器不可用时原样返回。
    """
    dirty = [s for s in shots if s.get("prompt_dirty")]
    if not dirty or not compiler_available():
        return shots, []
    res = run_compile_shots(prefix, ref_images, dirty, dialogue_mode=dialogue_mode,
                            rule_packs=project_rule_packs(project_id))
    by_uid = {c["uid"]: c for c in res["shots"]}
    out = []
    for s in shots:
        c = by_uid.get(s.get("uid") or "")
        if s.get("prompt_dirty") and c:
            ns = dict(s)
            ns.update({
                "prompt": c["prompt"],
                "video_prompt": c["video_prompt"],
                "dialogue": c["dialogue"],
                "duration": max(float(s.get("duration") or 5), float(c["recommended_duration"])),
                "prompt_dirty": False,
            })
            out.append(ns)
        else:
            out.append(s)
    apply_compiled_to_project(project_id, res["shots"])
    return out, res["shots"]
