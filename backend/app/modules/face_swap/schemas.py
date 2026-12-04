from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, model_validator

ProviderChoice = Literal["auto", "lan_comfyui", "local_mock"]
HyperSwapModelChoice = Literal[
    "auto",
    "inswapper_128.onnx",
    "hyperswap_1a_256.onnx",
    "hyperswap_1c_256.onnx",
]
RestoreModelChoice = Literal[
    "GPEN-BFR-512.onnx",
    "codeformer-v0.1.0.pth",
    "GFPGANv1.4.pth",
    "none",
]


class FaceMappingItem(BaseModel):
    target_face_index: int = Field(default=0, ge=0, le=20)
    source_asset_id: str | None = None
    source_asset_ids: list[str] = Field(default_factory=list, max_length=5)
    identity_id: str | None = None
    source_face_index: int = Field(default=0, ge=0, le=20)

    @model_validator(mode="after")
    def check_source_present(self) -> FaceMappingItem:
        if not self.source_asset_id and not self.source_asset_ids and not self.identity_id:
            raise ValueError("每条人脸映射必须指定源人脸图片或人物档案")
        return self


class FaceSwapJobCreate(BaseModel):
    target_asset_id: str
    mappings: list[FaceMappingItem] = Field(..., min_length=1, max_length=10)
    provider: ProviderChoice = "auto"
    swapper_model: HyperSwapModelChoice = "auto"
    likeness_boost: float = Field(default=0.52, ge=0.30, le=0.90)
    color_match_strength: float = Field(default=0.85, ge=0.0, le=1.0)
    occlusion_protect: bool = True
    face_restore_model: RestoreModelChoice = "GPEN-BFR-512.onnx"
    face_restore_visibility: float = Field(default=0.80, ge=0.0, le=1.0)
    codeformer_weight: float = Field(default=0.80, ge=0.0, le=1.0)


class ResolvedFaceMapping(BaseModel):
    target_face_index: int
    source_asset_ids: list[str]
    source_face_index: int
    label: str = ""
