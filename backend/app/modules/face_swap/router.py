from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import get_current_user
from app.core.database import get_db
from app.core.models import User
from app.modules.face_swap.schemas import FaceSwapJobCreate
from app.modules.face_swap.service import submit_faceswap_job
from app.platform.schemas import TaskRead

router = APIRouter(prefix="/face-swap", tags=["module-face-swap"])


@router.get("/presets")
async def get_faceswap_presets() -> dict[str, Any]:
    return {
        "swap_modes": [
            {
                "id": "bones_instantid",
                "label": "骨相高相似重绘 (InstantID + Juggernaut-XL)",
                "description": "重塑脸型胖瘦、下颌角与皮肤毛孔，解决脸型差异导致不像本人的问题（8~10秒）",
            },
            {
                "id": "fast_boost",
                "label": "极速五官精修 (ReActor + FaceBoost GPEN)",
                "description": "底图脸型轮廓 100% 不动，仅高清替换内五官，适合脸型接近场景（1~2秒）",
            },
        ],
        "restore_models": [
            {
                "id": "GPEN-BFR-512.onnx",
                "label": "GPEN-BFR-512 忠实原貌超分（首选推荐）",
                "description": "高保真还原单双睑、眼神与鼻翼原本特征，避免网红脸篡改",
            },
            {
                "id": "codeformer-v0.1.0.pth",
                "label": "CodeFormer 高保真肤质修复",
                "description": "建议保持保真权重 >= 0.75，适合低清模糊源图",
            },
            {
                "id": "GFPGANv1.4.pth",
                "label": "GFPGAN v1.4 五官锐化修复",
                "description": "眉眼唇部轮廓锐利清晰",
            },
            {
                "id": "none",
                "label": "关闭超分修复",
                "description": "仅原始像素替换",
            },
        ],
        "defaults": {
            "swap_mode": "bones_instantid",
            "face_restore_model": "GPEN-BFR-512.onnx",
            "face_restore_visibility": 0.90,
            "codeformer_weight": 0.80,
            "reshape_strength": 0.36,
            "identity_weight": 0.82,
            "provider": "auto",
        },
    }


@router.post("/jobs", response_model=TaskRead, status_code=status.HTTP_201_CREATED)
async def create_faceswap_job_endpoint(
    body: FaceSwapJobCreate,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> TaskRead:
    try:
        return await submit_faceswap_job(db, user, body)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
