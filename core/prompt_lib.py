#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
提示词库：从 prompts/ 目录加载 TOML 模板与规则，按「基础层 + 项目启用的规则包」合并。

目录约定
    prompts/base/*.toml    所有项目共用（引擎语法、通用改写规则、LLM 系统提示词）
    prompts/packs/*.toml   规则包，只对显式启用它的项目生效（如某部剧的场景专用规则）

合并语义（规则包覆盖基础层）
    - 表（table）递归合并，同名键以规则包为准；
    - 带 id 的表数组（[[rewrite]] / [[anchor]] / [[iron_rules]] …）按 id 合并：
      同 id 整体替换，新 id 默认追加到末尾，或用 insert_before = "<id>" 插到指定项前面；
    - 其他值直接替换。

模板语法
    {{ name }} 或 {{ a.b }}。某一行只有一个占位符且渲染结果为空字符串时，整行删除。
    TOML 多行字符串收尾 ''' 单独成行时带来的那一个结尾换行会被去掉。
"""
import functools
import os
import re
import tomllib

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PROMPTS_DIR = os.path.join(ROOT, "prompts")
BASE_DIR = os.path.join(PROMPTS_DIR, "base")
PACK_DIR = os.path.join(PROMPTS_DIR, "packs")

_PLACEHOLDER_RE = re.compile(r"\{\{\s*([A-Za-z_][\w.]*)\s*\}\}")
_LINE_PLACEHOLDER_RE = re.compile(r"^\{\{\s*([A-Za-z_][\w.]*)\s*\}\}$")
_FLAG_MAP = {"i": re.I, "s": re.S, "m": re.M}


class PromptError(Exception):
    pass


# ---------------------------------------------------------------------------
# 加载与合并
# ---------------------------------------------------------------------------

def _load_toml(path):
    with open(path, "rb") as f:
        try:
            return tomllib.load(f)
        except tomllib.TOMLDecodeError as e:
            raise PromptError(f"{os.path.relpath(path, ROOT)} 解析失败：{e}") from e


def _is_id_list(val):
    return isinstance(val, list) and val and all(isinstance(x, dict) and "id" in x for x in val)


def _merge_id_list(base, extra, where):
    out = [dict(x) for x in base]
    for item in extra:
        item = dict(item)
        before = item.pop("insert_before", None)
        idx = next((i for i, x in enumerate(out) if x["id"] == item["id"]), None)
        if idx is not None:
            out[idx] = item
            continue
        if before:
            pos = next((i for i, x in enumerate(out) if x["id"] == before), None)
            if pos is None:
                raise PromptError(f"{where}: insert_before 指向不存在的 id「{before}」")
            out.insert(pos, item)
        else:
            out.append(item)
    return out


def _merge(base, extra, where, strict):
    """strict=True 用于合并多个基础层文件：同一个键不允许被两个文件同时定义。"""
    out = dict(base)
    for key, val in extra.items():
        path = f"{where}.{key}" if where else key
        if key not in out:
            out[key] = val if not _is_id_list(val) else _merge_id_list([], val, path)
        elif isinstance(out[key], dict) and isinstance(val, dict):
            out[key] = _merge(out[key], val, path, strict)
        elif strict:
            raise PromptError(f"基础层提示词键「{path}」被重复定义")
        elif _is_id_list(out[key]) and _is_id_list(val):
            out[key] = _merge_id_list(out[key], val, path)
        else:
            out[key] = val
    return out


def _toml_files(directory):
    if not os.path.isdir(directory):
        return []
    return sorted(os.path.join(directory, f) for f in os.listdir(directory) if f.endswith(".toml"))


@functools.lru_cache(maxsize=1)
def _base_data():
    data = {}
    for path in _toml_files(BASE_DIR):
        data = _merge(data, _load_toml(path), "", strict=True)
    if not data:
        raise PromptError(f"找不到基础提示词目录 {BASE_DIR}")
    return data


@functools.lru_cache(maxsize=None)
def _pack_data(pack_id):
    path = os.path.join(PACK_DIR, f"{pack_id}.toml")
    if not re.fullmatch(r"[a-z0-9_]+", pack_id or "") or not os.path.isfile(path):
        raise PromptError(f"规则包「{pack_id}」不存在")
    data = _load_toml(path)
    data.pop("pack", None)
    return data


def available_packs():
    """返回 [{id, name, description}]，供 API / 前端列出可选规则包。"""
    out = []
    for path in _toml_files(PACK_DIR):
        pid = os.path.splitext(os.path.basename(path))[0]
        meta = _load_toml(path).get("pack") or {}
        out.append({"id": pid, "name": meta.get("name") or pid, "description": meta.get("description") or ""})
    return out


def normalize_packs(packs):
    """去重、去空、校验存在性，保持顺序。"""
    seen = []
    for p in packs or ():
        p = str(p or "").strip()
        if p and p not in seen:
            _pack_data(p)
            seen.append(p)
    return tuple(seen)


def reload():
    """测试或热更新时清空缓存。"""
    _base_data.cache_clear()
    _pack_data.cache_clear()
    get_prompts.cache_clear()


@functools.lru_cache(maxsize=64)
def _get_prompts_cached(packs):
    data = _base_data()
    for p in packs:
        data = _merge(data, _pack_data(p), "", strict=False)
    return PromptSet(data, packs)


def get_prompts(packs=()):
    return _get_prompts_cached(normalize_packs(packs))


get_prompts.cache_clear = _get_prompts_cached.cache_clear


# ---------------------------------------------------------------------------
# 渲染
# ---------------------------------------------------------------------------

def _lookup(vars_, name):
    cur = vars_
    for part in name.split("."):
        if not isinstance(cur, dict) or part not in cur:
            raise PromptError(f"模板变量「{name}」未提供")
        cur = cur[part]
    if isinstance(cur, (dict, list)):
        raise PromptError(f"模板变量「{name}」不是标量")
    return str(cur)


def render(template, **vars_):
    if template.endswith("\n"):
        template = template[:-1]
    lines = []
    for line in template.split("\n"):
        m = _LINE_PLACEHOLDER_RE.match(line)
        if m:
            val = _lookup(vars_, m.group(1))
            if val == "":
                continue
            lines.append(val)
            continue
        lines.append(_PLACEHOLDER_RE.sub(lambda mm: _lookup(vars_, mm.group(1)), line))
    return "\n".join(lines)


@functools.lru_cache(maxsize=1024)
def compile_regex(pattern, flags="i"):
    fl = 0
    for ch in flags or "":
        if ch not in _FLAG_MAP:
            raise PromptError(f"不支持的正则 flag「{ch}」")
        fl |= _FLAG_MAP[ch]
    try:
        return re.compile(pattern, fl)
    except re.error as e:
        raise PromptError(f"正则编译失败「{pattern}」：{e}") from e


# ---------------------------------------------------------------------------
# PromptSet
# ---------------------------------------------------------------------------

class PromptSet:
    def __init__(self, data, packs):
        self.data = data
        self.packs = packs
        self._validate()

    # ---- 取值 ----
    def get(self, key, default=None):
        cur = self.data
        for part in key.split("."):
            if not isinstance(cur, dict) or part not in cur:
                if default is not None:
                    return default
                raise PromptError(f"提示词键「{key}」不存在（启用规则包：{list(self.packs) or '无'}）")
            cur = cur[part]
        return cur

    def t(self, key, **vars_):
        """渲染模板。自动注入 examples（示例词）供模板引用。"""
        tpl = self.get(key)
        if not isinstance(tpl, str):
            raise PromptError(f"提示词键「{key}」不是字符串模板")
        vars_.setdefault("ex", self.data.get("examples") or {})
        return render(tpl, **vars_)

    def regex(self, key, flags="i"):
        return compile_regex(self.get(key), flags)

    # ---- 改写规则 ----
    def _cond_holds(self, cond, text, scene):
        if "scene_empty" in cond and bool(cond["scene_empty"]) != (not scene):
            return False
        if "scene" in cond and not compile_regex(cond["scene"], cond.get("flags", "i")).search(scene):
            return False
        if "text" in cond and not compile_regex(cond["text"], cond.get("flags", "i")).search(text):
            return False
        if "text_not" in cond and compile_regex(cond["text_not"], cond.get("flags", "i")).search(text):
            return False
        return True

    def rewrite(self, stage, text, scene="", vars_=None, warnings=None):
        """按顺序执行某个 stage 的全部 [[rewrite]] 组。组内 rules 依次 re.sub。

        组字段：stage, skip_if = [cond...]（任一满足则跳过整组）, warning（文本被改动时追加）
        规则字段：pattern, replace, flags（默认 i）, only_if = cond（不满足则跳过该条）
        cond 字段（同时满足）：scene / text / text_not（正则），scene_empty（布尔）
        replace 中可以使用 {{var}}，由 vars_ 提供。
        """
        out = text or ""
        if not out:
            return out
        scene = (scene or "").strip()
        for group in self.data.get("rewrite") or []:
            if group.get("stage") != stage:
                continue
            if any(self._cond_holds(c, out, scene) for c in group.get("skip_if") or []):
                continue
            before = out
            for rule in group.get("rules") or []:
                if rule.get("only_if") and not self._cond_holds(rule["only_if"], out, scene):
                    continue
                repl = render(rule.get("replace", ""), **(vars_ or {})) if "{{" in rule.get("replace", "") else rule.get("replace", "")
                out = compile_regex(rule["pattern"], rule.get("flags", "i")).sub(repl, out)
            if warnings is not None and out != before and group.get("warning") and group["warning"] not in warnings:
                warnings.append(group["warning"])
        return out

    # ---- 场景锚点 ----
    def match_anchor(self, text):
        for anchor in self.data.get("anchor") or []:
            if compile_regex(anchor["match"], anchor.get("flags", "i")).search(text or ""):
                return anchor
        return None

    # ---- 画面媒介（实拍 / 3D / 动画 / 插画）----
    def detect_medium(self, style_text):
        media = self.get("media")
        for item in media.get("rules") or []:
            if compile_regex(item["match"], item.get("flags", "i")).search(style_text or ""):
                return item["label"]
        return media["default"]

    # ---- LLM 编译铁律 ----
    def iron_rules(self):
        """返回 (完整文本, {rule_id: 序号})。序号随启用的规则包自动编排。"""
        items = self.get("llm.iron_rules")
        numbers = {r["id"]: i + 1 for i, r in enumerate(items)}
        body = "\n".join(f"{i + 1}. {self.t_str(r['text'])}" for i, r in enumerate(items))
        return f"{self.get('llm.iron_rules_title')}\n{body}\n", numbers

    def t_str(self, tpl, **vars_):
        vars_.setdefault("ex", self.data.get("examples") or {})
        return render(tpl, **vars_)

    # ---- 启动时校验，尽早暴露写错的正则和缺失的键 ----
    def _validate(self):
        for group in self.data.get("rewrite") or []:
            if "stage" not in group:
                raise PromptError(f"[[rewrite]] {group.get('id')} 缺少 stage")
            for rule in group.get("rules") or []:
                compile_regex(rule["pattern"], rule.get("flags", "i"))
        for anchor in self.data.get("anchor") or []:
            compile_regex(anchor["match"], anchor.get("flags", "i"))
