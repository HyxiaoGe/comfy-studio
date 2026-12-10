from __future__ import annotations

from typing import Any

from app.modules.face_swap.workflow_builder import _add_source_batch_nodes
from app.modules.universe.themes import DEFAULT_NEGATIVE_PROMPT


def build_flux_kontext_universe_workflow(
    *,
    unet_name: str = "flux1-dev-kontext_fp8_scaled.safetensors",
    clip_l_name: str = "clip_l.safetensors",
    t5_name: str = "t5xxl_fp8_e4m3fn_scaled.safetensors",
    vae_name: str = "ae.safetensors",
    positive_prompt: str,
    source_comfy_image: str,
    width: int = 960,
    height: int = 720,
    seed: int = 42,
    steps: int = 14,
    guidance: float = 2.6,
) -> dict[str, Any]:
    """
    Native FLUX.1 Kontext Dev Parallel Universe Workflow:
    Encodes the full source portrait latent directly into FLUX DiT ReferenceLatent attention,
    preserving 100% of facial identity, bone structure, hairstyle, dreadlocks/blonde hair,
    eyeglasses, skin tone, and age while re-shooting the character in a new cinema world.
    """
    if not source_comfy_image:
        raise ValueError("source_comfy_image cannot be empty")

    return {
        "unet": {
            "class_type": "UNETLoader",
            "inputs": {"unet_name": unet_name, "weight_dtype": "default"},
            "_meta": {"title": "加载 FLUX.1 Kontext 角色一致性引擎"},
        },
        "clip": {
            "class_type": "DualCLIPLoader",
            "inputs": {
                "clip_name1": clip_l_name,
                "clip_name2": t5_name,
                "type": "flux",
                "device": "default",
            },
            "_meta": {"title": "加载 T5-XXL 电影镜头语义编码器"},
        },
        "vae": {
            "class_type": "VAELoader",
            "inputs": {"vae_name": vae_name},
            "_meta": {"title": "加载高清潜空间解码器"},
        },
        "src_load": {
            "class_type": "LoadImage",
            "inputs": {"image": source_comfy_image},
            "_meta": {"title": "读取主角全貌与发型骨相特征"},
        },
        "src_scale": {
            "class_type": "FluxKontextImageScale",
            "inputs": {"image": ["src_load", 0]},
            "_meta": {"title": "规范化主角参考图比例"},
        },
        "src_encode": {
            "class_type": "VAEEncode",
            "inputs": {"pixels": ["src_scale", 0], "vae": ["vae", 0]},
            "_meta": {"title": "提取主角全维特征潜空间"},
        },
        "pos_text": {
            "class_type": "CLIPTextEncode",
            "inputs": {"clip": ["clip", 0], "text": positive_prompt},
            "_meta": {"title": "编译平行宇宙场景与锁人指令"},
        },
        "ref_cond": {
            "class_type": "ReferenceLatent",
            "inputs": {"conditioning": ["pos_text", 0], "latent": ["src_encode", 0]},
            "_meta": {"title": "锁定主角骨相、发型与五官神韵"},
        },
        "guidance": {
            "class_type": "FluxGuidance",
            "inputs": {"conditioning": ["ref_cond", 0], "guidance": round(float(guidance), 2)},
            "_meta": {"title": "注入电影光影引导系数"},
        },
        "neg_zero": {
            "class_type": "ConditioningZeroOut",
            "inputs": {"conditioning": ["pos_text", 0]},
            "_meta": {"title": "初始化零负向条件"},
        },
        "latent": {
            "class_type": "EmptySD3LatentImage",
            "inputs": {"width": int(width), "height": int(height), "batch_size": 1},
            "_meta": {"title": "创建电影银幕画幅"},
        },
        "sampler": {
            "class_type": "KSampler",
            "inputs": {
                "model": ["unet", 0],
                "positive": ["guidance", 0],
                "negative": ["neg_zero", 0],
                "latent_image": ["latent", 0],
                "seed": int(seed),
                "steps": int(steps),
                "cfg": 1.0,
                "sampler_name": "euler",
                "scheduler": "simple",
                "denoise": 1.0,
            },
            "_meta": {"title": "FLUX.1 Kontext 实拍平行宇宙大片"},
        },
        "decode": {
            "class_type": "VAEDecode",
            "inputs": {"samples": ["sampler", 0], "vae": ["vae", 0]},
            "_meta": {"title": "显影冲印 35mm 高清原片"},
        },
        "save_out": {
            "class_type": "SaveImage",
            "inputs": {"filename_prefix": "cs_v3_universe_kx", "images": ["decode", 0]},
            "_meta": {"title": "导出平行宇宙成片"},
        },
    }


def build_universe_comfy_workflow(
    *,
    checkpoint_name: str,
    positive_prompt: str,
    negative_prompt: str = DEFAULT_NEGATIVE_PROMPT,
    width: int = 1152,
    height: int = 896,
    seed: int = 42,
    steps: int = 22,
    cfg: float = 3.7,
    source_comfy_images: list[str],
    kps_guide_comfy_image: str | None = None,
    use_instantid: bool = False,
    instantid_file: str = "ip-adapter.bin",
    instantid_controlnet: str = "instantid-controlnet-sdxl.safetensors",
    use_v2_pro: bool = True,
    likeness_boost: float = 0.68,
) -> dict[str, Any]:
    """Fallback SDXL + InstantID / V2.3 workflow when FLUX.1 Kontext UNet is not installed."""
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
            "_meta": {"title": "注入画质与防过曝负向约束"},
        },
        "latent": {
            "class_type": "EmptyLatentImage",
            "inputs": {"width": int(width), "height": int(height), "batch_size": 1},
            "_meta": {"title": "初始化宽银幕画幅"},
        },
    }

    batch_ref = _add_source_batch_nodes(workflow, "uni_src", source_comfy_images)

    model_ref: list[Any] = ["ckpt", 0]
    pos_ref: list[Any] = ["pos", 0]
    neg_ref: list[Any] = ["neg", 0]
    eff_cfg = round(float(cfg), 2)

    if use_instantid and kps_guide_comfy_image:
        workflow["iid_model"] = {
            "class_type": "InstantIDModelLoader",
            "inputs": {"instantid_file": instantid_file},
            "_meta": {"title": "加载 InstantID 骨相特征适配器"},
        }
        workflow["iid_face"] = {
            "class_type": "InstantIDFaceAnalysis",
            "inputs": {"provider": "CUDA"},
            "_meta": {"title": "AntelopeV2 真人骨相分析"},
        }
        workflow["iid_cn"] = {
            "class_type": "ControlNetLoader",
            "inputs": {"control_net_name": instantid_controlnet},
            "_meta": {"title": "加载五官空间构图网格"},
        }
        workflow["kps_load"] = {
            "class_type": "LoadImage",
            "inputs": {"image": kps_guide_comfy_image, "upload": "image"},
            "_meta": {"title": "加载中近景黄金构图锚点"},
        }
        workflow["iid_apply"] = {
            "class_type": "ApplyInstantIDAdvanced",
            "inputs": {
                "instantid": ["iid_model", 0],
                "insightface": ["iid_face", 0],
                "control_net": ["iid_cn", 0],
                "image": batch_ref,
                "image_kps": ["kps_load", 0],
                "model": ["ckpt", 0],
                "positive": ["pos", 0],
                "negative": ["neg", 0],
                "ip_weight": 0.80,
                "cn_strength": 0.58,
                "start_at": 0.0,
                "end_at": 0.88,
                "noise": 0.15,
                "combine_embeds": "norm average",
            },
            "_meta": {"title": "注入主角真实头骨与神态"},
        }
        model_ref = ["iid_apply", 0]
        pos_ref = ["iid_apply", 1]
        neg_ref = ["iid_apply", 2]
        eff_cfg = min(eff_cfg, 3.7)

    workflow["sampler"] = {
        "class_type": "KSampler",
        "inputs": {
            "seed": int(seed),
            "steps": int(steps),
            "cfg": eff_cfg,
            "sampler_name": "dpmpp_2m_sde",
            "scheduler": "karras",
            "denoise": 1.0,
            "model": model_ref,
            "positive": pos_ref,
            "negative": neg_ref,
            "latent_image": ["latent", 0],
        },
        "_meta": {"title": "渲染平行宇宙场景"},
    }
    workflow["decode"] = {
        "class_type": "VAEDecode",
        "inputs": {"samples": ["sampler", 0], "vae": ["ckpt", 2]},
        "_meta": {"title": "解码高清电影原片"},
    }

    if use_v2_pro:
        workflow["face_lock"] = {
            "class_type": "StudioFaceFusionProSwap",
            "inputs": {
                "target_image": ["decode", 0],
                "source_images": batch_ref,
                "target_face_index": 0,
                "swapper_model": "hyperswap_1a_256.onnx" if use_instantid else "auto",
                "pixel_boost": "256x256",
                "likeness_boost": round(float(likeness_boost), 2),
                "restore_model": "GPEN-BFR-512.onnx",
                "restore_visibility": 0.72,
                "codeformer_weight": 0.80,
                "color_match_strength": 0.55 if use_instantid else 0.85,
                "occlusion_protect": True,
                "target_bbox_hint": "",
            },
            "_meta": {"title": "V2.3 256px 高保真五官微距锁死"},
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
                "face_restore_visibility": 0.80,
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
