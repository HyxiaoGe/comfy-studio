from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class ComfyMappingInput:
    target_face_index: int
    source_comfy_image: str = ""
    source_comfy_images: list[str] = field(default_factory=list)
    source_face_index: int = 0
    target_bbox: dict[str, float] | None = None

    @property
    def all_sources(self) -> list[str]:
        if self.source_comfy_images:
            return self.source_comfy_images
        return [self.source_comfy_image] if self.source_comfy_image else []


def _add_source_batch_nodes(
    workflow: dict[str, Any], prefix: str, source_images: list[str]
) -> list[Any]:
    """Load 1..N uniform 640x640 reference portraits and chain them into a single IMAGE batch."""
    if not source_images:
        raise ValueError("source_images cannot be empty")

    first_id = f"{prefix}_load_0"
    workflow[first_id] = {
        "class_type": "LoadImage",
        "inputs": {"image": source_images[0], "upload": "image"},
        "_meta": {"title": "加载源人脸参考 #1"},
    }
    current_ref: list[Any] = [first_id, 0]

    for i, img_name in enumerate(source_images[1:], start=1):
        load_id = f"{prefix}_load_{i}"
        batch_id = f"{prefix}_batch_{i}"
        workflow[load_id] = {
            "class_type": "LoadImage",
            "inputs": {"image": img_name, "upload": "image"},
            "_meta": {"title": f"加载源人脸参考 #{i + 1}"},
        }
        workflow[batch_id] = {
            "class_type": "ImageBatch",
            "inputs": {
                "image1": current_ref,
                "image2": [load_id, 0],
            },
            "_meta": {"title": f"合并多角度源人脸批次 #{i + 1}"},
        }
        current_ref = [batch_id, 0]

    return current_ref


def build_facefusion_v2_workflow(
    *,
    target_comfy_image: str,
    mappings: list[ComfyMappingInput],
    swapper_model: str = "auto",
    pixel_boost: str = "256x256",
    likeness_boost: float = 0.52,
    face_restore_model: str = "GPEN-BFR-512.onnx",
    face_restore_visibility: float = 0.80,
    codeformer_weight: float = 0.80,
    color_match_strength: float = 0.85,
    occlusion_protect: bool = True,
) -> dict[str, Any]:
    """
    Unified V2.3 Multi-Band Adaptive Face-Swap Workflow:
    - Auto Pose-Routing (Frontal InSwapper + Steep Side-Angle HyperSwap-1A 256)
    - Pose-Matched Multi-Photo Embedding Fusion
    - Eroded Skin-Safe Inner T-Zone Mask + 4-Level Burt-Adelson Laplacian Pyramid Blending
    - Frequency-Separation LAB Relighting + Camera-Matched Sharpness/Grain + XSeg Frame Shield
    """
    if not mappings:
        raise ValueError("At least one face mapping is required")

    workflow: dict[str, Any] = {
        "target_load": {
            "class_type": "LoadImage",
            "inputs": {"image": target_comfy_image, "upload": "image"},
            "_meta": {"title": "加载目标底图"},
        }
    }

    current_image_ref: list[Any] = ["target_load", 0]

    for idx, m in enumerate(mappings):
        srcs = m.all_sources
        batch_ref = _add_source_batch_nodes(workflow, f"v2_src_{idx}", srcs)

        bbox_hint = ""
        if m.target_bbox and all(k in m.target_bbox for k in ("x", "y", "w", "h")):
            tb = m.target_bbox
            bbox_hint = f"{tb['x']:.5f},{tb['y']:.5f},{tb['w']:.5f},{tb['h']:.5f}"

        swap_node_id = f"v2_pro_swap_{idx}"
        workflow[swap_node_id] = {
            "class_type": "StudioFaceFusionProSwap",
            "inputs": {
                "target_image": current_image_ref,
                "source_images": batch_ref,
                "target_face_index": int(m.target_face_index),
                "swapper_model": swapper_model,
                "pixel_boost": pixel_boost,
                "likeness_boost": round(float(likeness_boost), 2),
                "restore_model": face_restore_model,
                "restore_visibility": round(float(face_restore_visibility), 2),
                "codeformer_weight": round(float(codeformer_weight), 2),
                "color_match_strength": round(float(color_match_strength), 2),
                "occlusion_protect": bool(occlusion_protect),
                "target_bbox_hint": bbox_hint,
            },
            "_meta": {
                "title": f"金字塔无痕换脸精修 (目标 #{m.target_face_index + 1})"
            },
        }
        current_image_ref = [swap_node_id, 0]

    workflow["save_out"] = {
        "class_type": "SaveImage",
        "inputs": {
            "filename_prefix": "cs_v3_swap",
            "images": current_image_ref,
        },
        "_meta": {"title": "导出无痕换脸成图"},
    }
    return workflow


def build_reactor_faceswap_workflow(
    *,
    target_comfy_image: str,
    mappings: list[ComfyMappingInput],
    swap_model: str = "inswapper_128.onnx",
    face_detector: str = "retinaface_resnet50",
    face_restore_model: str = "GPEN-BFR-512.onnx",
    face_restore_visibility: float = 0.90,
    codeformer_weight: float = 0.80,
) -> dict[str, Any]:
    """Automatic fallback workflow when running against a plain ReActor-only ComfyUI node."""
    if not mappings:
        raise ValueError("At least one face mapping is required")

    workflow: dict[str, Any] = {
        "target_load": {
            "class_type": "LoadImage",
            "inputs": {"image": target_comfy_image, "upload": "image"},
            "_meta": {"title": "加载目标底图"},
        }
    }

    current_image_ref: list[Any] = ["target_load", 0]

    for idx, m in enumerate(mappings):
        srcs = m.all_sources
        batch_ref = _add_source_batch_nodes(workflow, f"src_{idx}", srcs)

        opt_id = f"reactor_opt_{idx}"
        workflow[opt_id] = {
            "class_type": "ReActorOptions",
            "inputs": {
                "input_faces_order": "left-right",
                "input_faces_index": str(m.target_face_index),
                "detect_gender_input": "no",
                "source_faces_order": "large-small",
                "source_faces_index": "0",
                "detect_gender_source": "no",
                "console_log_level": 1,
                "restore_swapped_only": True,
            },
            "_meta": {"title": f"人脸排序对齐 (目标 #{m.target_face_index + 1})"},
        }

        swap_inputs: dict[str, Any] = {
            "enabled": True,
            "input_image": current_image_ref,
            "swap_model": swap_model,
            "facedetection": face_detector,
            "face_restore_model": "none",
            "face_restore_visibility": 1.0,
            "codeformer_weight": round(float(codeformer_weight), 2),
            "options": [opt_id, 0],
        }

        if face_restore_model != "none":
            boost_id = f"reactor_boost_{idx}"
            workflow[boost_id] = {
                "class_type": "ReActorFaceBoost",
                "inputs": {
                    "enabled": True,
                    "boost_model": face_restore_model,
                    "interpolation": "Lanczos",
                    "visibility": round(float(face_restore_visibility), 2),
                    "codeformer_weight": round(float(codeformer_weight), 2),
                    "restore_with_main_after": False,
                },
                "_meta": {"title": f"FaceBoost 块内高清超分 ({face_restore_model})"},
            }
            swap_inputs["face_boost"] = [boost_id, 0]

        if len(srcs) > 1:
            blend_id = f"reactor_blend_{idx}"
            workflow[blend_id] = {
                "class_type": "ReActorBuildFaceModel",
                "inputs": {
                    "save_mode": False,
                    "send_only": False,
                    "face_model_name": "studio_mem_blend",
                    "compute_method": "Mean",
                    "images": batch_ref,
                },
                "_meta": {"title": f"融合 {len(srcs)} 张源脸特征向量"},
            }
            swap_inputs["face_model"] = [blend_id, 0]
        else:
            swap_inputs["source_image"] = batch_ref

        swap_node_id = f"reactor_swap_{idx}"
        workflow[swap_node_id] = {
            "class_type": "ReActorFaceSwapOpt",
            "inputs": swap_inputs,
            "_meta": {"title": f"ReActor 换脸回退模式 (目标 #{m.target_face_index + 1})"},
        }
        current_image_ref = [swap_node_id, 0]

    workflow["save_out"] = {
        "class_type": "SaveImage",
        "inputs": {
            "filename_prefix": "cs_v3_swap",
            "images": current_image_ref,
        },
        "_meta": {"title": "导出换脸成图"},
    }
    return workflow
