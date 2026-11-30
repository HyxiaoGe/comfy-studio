#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
ComfyUI 批量生图流水线 —— SDXL
用法：
    python -m core.image_runner --images presets/kitchen_cat_images.json
"""

import argparse
import copy
import os
import re
import sys
import uuid

from core.comfy_client import (
    DEFAULT_SERVER,
    download_outputs,
    ensure_api_workflow,
    list_workflow_nodes,
    load_json,
    node_title,
    queue_prompt,
    text_key,
    text_nodes,
    wait_history,
)

DEFAULT_TIMEOUT = 600
POLL_INTERVAL = 5
DEFAULT_SEED = 42


def pick_prompt_nodes(workflow, pinned_pos=None, pinned_neg=None):
    """自动识别正/负提示词节点。"""
    ensure_api_workflow(workflow)
    candidates = text_nodes(workflow)
    if not candidates:
        raise RuntimeError("workflow 里找不到带 text/prompt 输入的节点")

    def find(pinned, word, key_name):
        if pinned is not None:
            for node_id, node in candidates:
                if node_id == str(pinned):
                    return node_id, node
            raise RuntimeError(
                "配置里的 %s %r 不在 workflow 的 text 节点里，可用 --list-nodes 查看"
                % (key_name, pinned)
            )
        for node_id, node in candidates:
            if word in node_title(node).lower():
                return node_id, node
        return None

    pos = find(pinned_pos, "positive", "prompt_node")
    neg = find(pinned_neg, "negative", "negative_node")
    if pos is None:
        text_encode = [
            (i, n) for i, n in candidates if "TextEncode" in (n.get("class_type") or "")
        ]
        pool = text_encode or candidates
        pos = max(pool, key=lambda kv: len(kv[1]["inputs"].get(text_key(kv[1])) or ""))
    if neg is None:
        rest = [(i, n) for i, n in candidates if i != pos[0]]
        if len(candidates) == 2 and rest:
            neg = rest[0]
    return pos, neg


def build_image_workflow(
    template,
    image,
    pos_id,
    neg_id,
    seed,
    negative_prompt,
    width=None,
    height=None,
    ckpt_name=None,
):
    wf = copy.deepcopy(template)
    node = wf[pos_id]
    node["inputs"][text_key(node) or "text"] = image["prompt"]
    if neg_id is not None and negative_prompt:
        nnode = wf[neg_id]
        nnode["inputs"][text_key(nnode) or "text"] = negative_prompt
    for n in wf.values():
        if not isinstance(n, dict):
            continue
        cls = n.get("class_type") or ""
        inputs = n.get("inputs") or {}
        if ckpt_name and cls == "CheckpointLoaderSimple" and "ckpt_name" in inputs:
            inputs["ckpt_name"] = ckpt_name
        if isinstance(inputs.get("seed"), int):
            inputs["seed"] = seed
        if isinstance(inputs.get("noise_seed"), int):
            inputs["noise_seed"] = seed
        if isinstance(inputs.get("filename_prefix"), str):
            inputs["filename_prefix"] = image["id"]
        if (
            width
            and height
            and "Latent" in cls
            and isinstance(inputs.get("width"), int)
            and isinstance(inputs.get("height"), int)
        ):
            inputs["width"] = int(width)
            inputs["height"] = int(height)
    return wf


def map_ref_character_tokens(text, ref_labels=None, target="kontext_multi"):
    """
    将统一的 [Character 1] / 角色1 / <Picture 1> / <Subject 1> / 自定义角色名 映射为各模型原生参考语法：
    - kontext_single: "the person from the reference image"
    - kontext_multi:  "the person in Reference Image 1" / "Reference Image 2" ...
    - h3_subject:     "<Subject 1>" / "<Subject 2>" ... (MiniMax H3 Ref2VA 官方主体标签)
    - h3_r2v:         "<Picture 1>" / "<Picture 2>" ...
    - bailian_r2v:    "character1" / "character2" ...
    - plain:          "the first character" / "the second character" ...
    """
    out = (text or "").strip()
    if not out:
        return ""
    ordinals = ["first", "second", "third", "fourth", "fifth"]
    labels = [str(x or "").strip() for x in (ref_labels or [])]
    max_slots = max(len(labels), 3)

    for idx in range(max_slots):
        num = idx + 1
        if target == "kontext_single":
            repl = "the person from the reference image"
        elif target == "kontext_multi":
            repl = f"the person in Reference Image {num}"
        elif target == "h3_subject":
            repl = f"<Subject {num}>"
        elif target == "h3_r2v":
            repl = f"<Picture {num}>"
        elif target == "bailian_r2v":
            repl = f"character{num}"
        else:
            ord_word = ordinals[idx] if idx < len(ordinals) else f"#{num}"
            repl = f"the {ord_word} character"

        patterns = [
            rf"\[\s*(?:Character|Role|Image|Picture|Subject)\s*{num}\s*\]",
            rf"<\s*(?:Picture|Image|Character|Subject)\s*{num}\s*>",
            rf"\b(?:Reference\s+Image|Character)\s*{num}\b",
            rf"(?:角色|人物|参考图)\s*{num}",
        ]
        custom_name = labels[idx] if idx < len(labels) else ""
        if custom_name and not re.match(r"^(?:角色|人物|参考图|role|char|character)\s*\d+$", custom_name, re.I):
            escaped = re.escape(custom_name)
            if re.search(r"[\u4e00-\u9fff]", custom_name):
                patterns.append(escaped)
            else:
                patterns.append(rf"\b{escaped}\b")

        for pat in patterns:
            out = re.sub(pat, repl, out, flags=re.I)

    out = re.sub(r"\s+,", ",", out)
    out = re.sub(r"\s{2,}", " ", out).strip()
    return out


def _sanitize_kontext_scene_prompt(raw_prompt, ref_count=1, ref_labels=None):
    """清理干扰参考图外貌/姿态的旧词，并采用 Change-First + Identity-Lock 结构构造 Kontext 编辑指令。"""
    clean = (raw_prompt or "").strip().rstrip(" ,.")
    if not clean:
        return "Keep the exact same person or people from the reference image unchanged in natural daylight."

    # 去掉 SDXL 文生图遗留的通用穿搭词与“双手插兜并排罚站”词，避免锁死肢体或覆盖参考图服饰
    clean = re.sub(
        r"\b(?:wearing|in)\s+(?:an?\s+)?(?:oversized\s+)?hoodie\b",
        "",
        clean,
        flags=re.I,
    )
    clean = re.sub(
        r"\bwith\s+(?:both\s+)?(?:their\s+|his\s+|her\s+)?hands?\s+in\s+(?:their\s+|his\s+|her\s+)?pockets?\b",
        "with natural relaxed hand gestures",
        clean,
        flags=re.I,
    )
    clean = re.sub(
        r"\bfrom\s+the\s+reference\s+images?\b",
        "",
        clean,
        flags=re.I,
    )
    target_mode = "kontext_multi" if ref_count > 1 else "kontext_single"
    clean = map_ref_character_tokens(clean, ref_labels=ref_labels, target=target_mode)
    clean = re.sub(r"\s+,", ",", clean)
    clean = re.sub(r",\s*,+", ", ", clean)
    clean = re.sub(r"\s{2,}", " ", clean).strip(" ,.")

    # 若用户自己已经写了完整的 Edit / Place 指令头则只补尾部身份锚定
    has_edit_verb = bool(re.match(r"^(?:edit|place|put|transform|recreate)\b", clean, re.I))
    action_lead = clean if has_edit_verb else f"Place the reference character(s) into a new live-action scene with natural dynamic body language and expressive faces: {clean}"

    if ref_count > 1:
        lock_tail = (
            "Strictly preserve each character's distinct facial identity, ethnicity, age, eye color, hairstyle, "
            "facial hair/glasses, and exact outfit from their corresponding Reference Image (Reference Image 1, "
            "Reference Image 2, etc.) without blending or swapping features between characters or other people in the scene. "
            "Adapt their head angles, natural hand gestures, and facial expressions organically to the action, with consistent scene lighting on all faces."
        )
    else:
        lock_tail = (
            "Strictly preserve the exact facial identity, ethnicity, age, eye color, hairstyle, glasses/facial hair, "
            "and outfit of each person from the reference image without blending their features with background passersby or vendors, "
            "while naturally changing their body orientation, active hand gestures, and facial expressions to match the action."
        )
    return f"{action_lead}. {lock_tail}"


def build_kontext_workflow(
    template,
    prompt,
    seed=42,
    width=1344,
    height=768,
    ref_image_names=None,
    ref_labels=None,
    filename_prefix="kontext",
    unet_name=None,
    clip_l_name=None,
    t5_name=None,
    vae_name=None,
    turbo_lora_name=None,
    guidance=2.4,
    steps=20,
):
    """
    基于 FLUX.1 Kontext API 模板构造多角色参考跨场景工作流：
    每张参考图独立缩放与 VAE 编码，通过 ReferenceLatent 链式串联 +
    FluxKontextMultiReferenceLatentMethod(index_timestep_zero) 隔离多角色特征，消除拼图变形与串脸。
    """
    refs = [r for r in (ref_image_names or []) if isinstance(r, str) and r.strip()][:3]
    if not refs:
        raise ValueError("FLUX.1 Kontext 需要至少 1 张参考图")

    wf = copy.deepcopy(template)
    kontext_prompt = _sanitize_kontext_scene_prompt(
        prompt, ref_count=len(refs), ref_labels=ref_labels
    )

    try:
        w = max(512, min(2048, int(width or 1344)))
        h = max(512, min(2048, int(height or 768)))
    except (TypeError, ValueError):
        w, h = 1344, 768
    w -= w % 16
    h -= h % 16

    try:
        seed_val = max(0, int(seed))
    except (TypeError, ValueError):
        seed_val = 42

    eff_steps = 8 if turbo_lora_name else int(steps)

    if "1" in wf and unet_name:
        wf["1"]["inputs"]["unet_name"] = unet_name
    if "2" in wf:
        if clip_l_name:
            wf["2"]["inputs"]["clip_name1"] = clip_l_name
        if t5_name:
            wf["2"]["inputs"]["clip_name2"] = t5_name
    if "3" in wf and vae_name:
        wf["3"]["inputs"]["vae_name"] = vae_name

    model_out = ["1", 0]
    if turbo_lora_name:
        wf["kontext_turbo_lora"] = {
            "class_type": "LoraLoaderModelOnly",
            "inputs": {
                "model": ["1", 0],
                "lora_name": turbo_lora_name,
                "strength_model": 1.0,
            },
            "_meta": {"title": "Kontext Turbo 加速 LoRA"},
        }
        model_out = ["kontext_turbo_lora", 0]

    if "4" in wf:
        if wf["4"].get("class_type") == "CLIPTextEncode":
            wf["4"]["inputs"]["text"] = kontext_prompt
        else:
            wf["4"]["inputs"]["clip_l"] = kontext_prompt
            wf["4"]["inputs"]["t5xxl"] = kontext_prompt
            wf["4"]["inputs"]["guidance"] = float(guidance)

    # 第 1 张参考图走节点 10 -> 11 -> 12 -> 5；第 2~3 张各自独立缩放编码并链式串联 ReferenceLatent
    wf["10"]["inputs"]["image"] = refs[0]
    wf["11"]["inputs"]["image"] = ["10", 0]
    prev_cond = ["5", 0]

    for idx, ref_name in enumerate(refs[1:3], start=2):
        load_id = f"ref_load_{idx}"
        scale_id = f"ref_scale_{idx}"
        vae_id = f"ref_vae_{idx}"
        lat_id = f"ref_latent_{idx}"
        wf[load_id] = {
            "class_type": "LoadImage",
            "inputs": {"image": ref_name},
            "_meta": {"title": f"加载参考图{idx}"},
        }
        wf[scale_id] = {
            "class_type": "FluxKontextImageScale",
            "inputs": {"image": [load_id, 0]},
            "_meta": {"title": f"Kontext 规范缩放{idx}"},
        }
        wf[vae_id] = {
            "class_type": "VAEEncode",
            "inputs": {"pixels": [scale_id, 0], "vae": ["3", 0]},
            "_meta": {"title": f"VAE编码参考图{idx}"},
        }
        wf[lat_id] = {
            "class_type": "ReferenceLatent",
            "inputs": {"conditioning": prev_cond, "latent": [vae_id, 0]},
            "_meta": {"title": f"注入角色参考潜空间{idx}"},
        }
        prev_cond = [lat_id, 0]

    if len(refs) > 1:
        wf["ref_method"] = {
            "class_type": "FluxKontextMultiReferenceLatentMethod",
            "inputs": {
                "conditioning": prev_cond,
                "reference_latents_method": "index_timestep_zero",
            },
            "_meta": {"title": "多角色参考潜变量隔离"},
        }
        prev_cond = ["ref_method", 0]

    if "6" in wf:
        wf["6"]["inputs"]["conditioning"] = prev_cond
        wf["6"]["inputs"]["guidance"] = float(guidance)
    if "8" in wf:
        wf["8"]["inputs"]["width"] = w
        wf["8"]["inputs"]["height"] = h
    if "9" in wf:
        wf["9"]["inputs"]["model"] = model_out
        wf["9"]["inputs"]["seed"] = seed_val
        wf["9"]["inputs"]["steps"] = eff_steps
    if "16" in wf:
        wf["16"]["inputs"]["filename_prefix"] = filename_prefix

    return wf


def main(argv=None):
    ap = argparse.ArgumentParser(description="ComfyUI 批量生图流水线 —— SDXL")
    ap.add_argument("--images", default="presets/kitchen_cat_images.json", help="图片清单 JSON")
    ap.add_argument("--workflow", default=None, help="API 格式 workflow 路径")
    ap.add_argument("--list-nodes", action="store_true", help="只列出 workflow 节点")
    ap.add_argument("--dry-run", action="store_true", help="只校验配置不提交")
    ap.add_argument("--timeout", type=int, default=DEFAULT_TIMEOUT, help="单张超时秒数")
    args = ap.parse_args(argv)

    cfg = load_json(args.images)
    images = cfg.get("images") or []
    if not images:
        print("清单里没有图片（images 为空）", file=sys.stderr)
        return 2

    server = cfg.get("server") or DEFAULT_SERVER
    workflow_path = args.workflow or cfg.get("workflow") or "workflows/sdxl_image_api.json"
    template = load_json(workflow_path)

    if args.list_nodes:
        list_workflow_nodes(template)
        return 0

    (pos_id, pos_node), neg = pick_prompt_nodes(
        template, cfg.get("prompt_node"), cfg.get("negative_node")
    )
    neg_id = neg[0] if neg is not None else None
    negative_prompt = cfg.get("negative_prompt") or ""

    out_dir = cfg.get("out_dir") or os.path.join("outputs", "images")
    os.makedirs(out_dir, exist_ok=True)
    client_id = str(uuid.uuid4())
    done, failed = [], []

    for i, image in enumerate(images):
        seed = image.get("seed")
        if not isinstance(seed, int) or isinstance(seed, bool):
            seed = DEFAULT_SEED
        wf = build_image_workflow(
            template, image, pos_id, neg_id, seed,
            image.get("negative_prompt") or negative_prompt,
        )
        print("[%d/%d] %s：seed=%d" % (i + 1, len(images), image["id"], seed))
        if args.dry_run:
            done.append(image["id"])
            continue
        try:
            prompt_id = queue_prompt(server, wf, client_id)
            entry = wait_history(server, prompt_id, args.timeout, POLL_INTERVAL)
            saved = download_outputs(
                server, entry, out_dir, image["id"], media_keys=("images",), overwrite=True
            )
            done.append(image["id"])
            print("  %s 完成：%s" % (image["id"], ", ".join(saved)))
        except Exception as e:  # noqa: BLE001
            failed.append((image["id"], str(e)))
            print("  %s 失败：%s" % (image["id"], e), file=sys.stderr)

    print("\n完成 %d/%d，失败 %d" % (len(done), len(images), len(failed)))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
