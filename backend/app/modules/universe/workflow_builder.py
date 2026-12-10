from __future__ import annotations

from typing import Any

from app.modules.face_swap.workflow_builder import _add_source_batch_nodes
from app.modules.universe.themes import DEFAULT_NEGATIVE_PROMPT


def build_universe_comfy_workflow(
    *,
    checkpoint_name: str,
    positive_prompt: str,
    negative_prompt: str = DEFAULT_NEGATIVE_PROMPT,
    width: int = 1152,
    height: int = 896,
    seed: int = 42,
    steps: int = 22,
    cfg: float = 5.5,
    source_comfy_images: list[str],
    use_v2_pro: bool = True,
    likeness_boost: float = 0.56,
) -> dict[str, Any]:
    """Single-pass ComfyUI workflow: SDXL Cinematic Scene -> V2.3 Multi-Band Seamless Face Lock."""
    if not source_comfy_images:
        raise ValueError("source_comfy_images cannot be empty")

    workflow: dict[str, Any] = {
        "ckpt": {
            "class_type": "CheckpointLoaderSimple",
            "inputs": {"ckpt_name": checkpoint_name},
            "_meta": {"title": "加载电影级写实大模型"},
        },
        "pos": {
            "class_type": "CLIPTextEncode",
            "inputs": {"text": positive_prompt, "clip": ["ckpt", 1]},
            "_meta": {"title": "编译平行宇宙镜头语言"},
        },
        "neg": {
            "class_type": "CLIPTextEncode",
            "inputs": {"text": negative_prompt, "clip": ["ckpt", 1]},
            "_meta": {"title": "注入防遮挡与画质负向约束"},
        },
        "latent": {
            "class_type": "EmptyLatentImage",
            "inputs": {"width": int(width), "height": int(height), "batch_size": 1},
            "_meta": {"title": "初始化宽银幕画幅"},
        },
        "sampler": {
            "class_type": "KSampler",
            "inputs": {
                "seed": int(seed),
                "steps": int(steps),
                "cfg": round(float(cfg), 2),
                "sampler_name": "dpmpp_2m_sde",
                "scheduler": "karras",
                "denoise": 1.0,
                "model": ["ckpt", 0],
                "positive": ["pos", 0],
                "negative": ["neg", 0],
                "latent_image": ["latent", 0],
            },
            "_meta": {"title": "生成平行宇宙电影场景"},
        },
        "decode": {
            "class_type": "VAEDecode",
            "inputs": {"samples": ["sampler", 0], "vae": ["ckpt", 2]},
            "_meta": {"title": "解码高清电影原片"},
        },
    }

    batch_ref = _add_source_batch_nodes(workflow, "uni_src", source_comfy_images)

    if use_v2_pro:
        workflow["face_lock"] = {
            "class_type": "StudioFaceFusionProSwap",
            "inputs": {
                "target_image": ["decode", 0],
                "source_images": batch_ref,
                "target_face_index": 0,
                "swapper_model": "auto",
                "pixel_boost": "256x256",
                "likeness_boost": round(float(likeness_boost), 2),
                "restore_model": "GPEN-BFR-512.onnx",
                "restore_visibility": 0.78,
                "codeformer_weight": 0.80,
                "color_match_strength": 0.88,
                "occlusion_protect": True,
                "target_bbox_hint": "",
            },
            "_meta": {"title": "V2.3 金字塔无痕锁脸精修"},
        }
        final_ref: list[Any] = ["face_lock", 0]
    else:
        workflow["face_lock"] = {
            "class_type": "ReActorFaceSwap",
            "inputs": {
                "enabled": True,
                "input_image": ["decode", 0],
                "source_image": batch_ref,
                "swap_model": "inswapper_128.onnx",
                "facedetection": "retinaface_resnet50",
                "face_restore_model": "GPEN-BFR-512.onnx",
                "face_restore_visibility": 0.85,
                "codeformer_weight": 0.80,
                "detect_gender_input": "no",
                "detect_gender_source": "no",
                "input_faces_index": "0",
                "source_faces_index": "0",
                "console_log_level": 1,
            },
            "_meta": {"title": "ReActor 备用锁脸节点"},
        }
        final_ref = ["face_lock", 0]

    workflow["save_out"] = {
        "class_type": "SaveImage",
        "inputs": {"filename_prefix": "cs_v3_universe", "images": final_ref},
        "_meta": {"title": "导出平行宇宙成片"},
    }
    return workflow
