from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.compliance import apply_ai_provenance_metadata
from app.core.models import DetectedFace, Identity, MediaAsset, User
from app.core.storage import get_storage
from app.modules.face_swap.drivers import (
    SourceImageItem,
    SwapSourcePayload,
    execute_comfyui_faceswap,
    execute_mock_faceswap,
)
from app.modules.face_swap.schemas import FaceSwapJobCreate, ResolvedFaceMapping
from app.platform.identities import get_identity_reference_ids
from app.platform.media import build_media_url, create_image_asset_from_bytes
from app.platform.providers import ComfyUIClient
from app.platform.schemas import TaskRead
from app.platform.settings import get_runtime_settings
from app.platform.tasks import (
    TaskExecutionContext,
    TaskExecutionResult,
    create_and_dispatch_task,
    register_task_handler,
)

MODULE_NAME = "face_swap"
TASK_TYPE_IMAGE_SWAP = "image_swap"


async def _lookup_largest_face_bbox(
    db: AsyncSession, asset_id: str
) -> dict[str, float] | None:
    res = await db.execute(
        select(DetectedFace).where(DetectedFace.media_asset_id == asset_id)
    )
    rows = res.scalars().all()
    if not rows:
        return None
    best = max(
        rows,
        key=lambda r: float(r.bbox_json.get("w", 0)) * float(r.bbox_json.get("h", 0)),
    )
    return best.bbox_json


async def _lookup_primary_or_indexed_bbox(
    db: AsyncSession, asset_id: str, preferred_index: int = 0
) -> dict[str, float] | None:
    res = await db.execute(
        select(DetectedFace)
        .where(DetectedFace.media_asset_id == asset_id)
        .order_by(DetectedFace.face_index.asc())
    )
    rows = res.scalars().all()
    if not rows:
        return None
    for r in rows:
        if r.face_index == preferred_index:
            return r.bbox_json
    # Fallback to largest face bbox
    best = max(rows, key=lambda r: float(r.bbox_json.get("w", 0)) * float(r.bbox_json.get("h", 0)))
    return best.bbox_json


async def submit_faceswap_job(
    db: AsyncSession, user: User, req: FaceSwapJobCreate
) -> TaskRead:
    target_asset = await db.get(MediaAsset, req.target_asset_id)
    if target_asset is None:
        raise ValueError("目标底图不存在")

    resolved_mappings: list[ResolvedFaceMapping] = []
    seen_targets: set[int] = set()

    for m in req.mappings:
        if m.target_face_index in seen_targets:
            raise ValueError(f"目标人脸 #{m.target_face_index + 1} 存在重复映射")
        seen_targets.add(m.target_face_index)

        if m.identity_id:
            ident = await db.get(Identity, m.identity_id)
            if ident is None:
                raise ValueError(f"人物档案不存在：{m.identity_id}")
            ref_ids = get_identity_reference_ids(ident)
            resolved_mappings.append(
                ResolvedFaceMapping(
                    target_face_index=m.target_face_index,
                    source_asset_ids=ref_ids,
                    source_face_index=ident.face_index,
                    label=ident.name,
                )
            )
        else:
            raw_ids = list(m.source_asset_ids)
            if m.source_asset_id and m.source_asset_id not in raw_ids:
                raw_ids.insert(0, m.source_asset_id)
            if not raw_ids:
                raise ValueError("缺少源人脸图片")

            first_name = ""
            for sid in raw_ids[:5]:
                src_asset = await db.get(MediaAsset, sid)
                if src_asset is None:
                    raise ValueError(f"源人脸图片不存在：{sid}")
                if not first_name:
                    first_name = src_asset.filename
            resolved_mappings.append(
                ResolvedFaceMapping(
                    target_face_index=m.target_face_index,
                    source_asset_ids=raw_ids[:5],
                    source_face_index=m.source_face_index,
                    label=first_name,
                )
            )

    rt = await get_runtime_settings(db)
    chosen_provider = req.provider
    if chosen_provider == "auto":
        chosen_provider = "lan_comfyui"

    input_payload = {
        "target_asset_id": target_asset.id,
        "target_url": build_media_url(target_asset.id),
        "mappings": [item.model_dump() for item in resolved_mappings],
        "requested_provider": req.provider,
        "swapper_model": req.swapper_model,
        "likeness_boost": req.likeness_boost,
        "color_match_strength": req.color_match_strength,
        "occlusion_protect": req.occlusion_protect,
        "face_restore_model": req.face_restore_model,
        "face_restore_visibility": req.face_restore_visibility,
        "codeformer_weight": req.codeformer_weight,
    }

    return await create_and_dispatch_task(
        db,
        user=user,
        module=MODULE_NAME,
        task_type=TASK_TYPE_IMAGE_SWAP,
        network_mode=rt.network_mode,
        provider_name=chosen_provider,
        input_json=input_payload,
        credit_cost=0,
    )


async def handle_image_faceswap_task(ctx: TaskExecutionContext) -> TaskExecutionResult:
    payload = ctx.task.input_json
    target_asset_id: str = payload["target_asset_id"]
    raw_mappings: list[dict] = payload["mappings"]
    requested_provider: str = payload.get("requested_provider", "auto")
    swapper_model: str = payload.get("swapper_model", "auto")
    likeness_boost: float = float(payload.get("likeness_boost", 0.52))
    color_match_strength: float = float(payload.get("color_match_strength", 0.85))
    occlusion_protect: bool = bool(payload.get("occlusion_protect", True))
    restore_model: str = payload.get("face_restore_model", "GPEN-BFR-512.onnx")
    restore_vis: float = float(payload.get("face_restore_visibility", 0.80))
    cf_weight: float = float(payload.get("codeformer_weight", 0.80))

    storage = get_storage()
    target_asset = await ctx.db.get(MediaAsset, target_asset_id)
    if target_asset is None:
        raise RuntimeError("目标底图记录已丢失")

    await ctx.update_progress(8, "正在读取目标底图与多角度源人脸")
    target_bytes = await storage.get_bytes(target_asset.object_key)

    sources: list[SwapSourcePayload] = []
    for item in raw_mappings:
        src_ids: list[str] = item.get("source_asset_ids") or []
        if not src_ids and item.get("source_asset_id"):
            src_ids = [item["source_asset_id"]]

        src_items: list[SourceImageItem] = []
        pref_src_idx = int(item.get("source_face_index", 0))
        for sid in src_ids[:5]:
            src_asset = await ctx.db.get(MediaAsset, sid)
            if src_asset is None:
                raise RuntimeError(f"源人脸资源已丢失：{sid}")
            s_bytes = await storage.get_bytes(src_asset.object_key)
            s_bbox = await _lookup_largest_face_bbox(ctx.db, src_asset.id)
            src_items.append(
                SourceImageItem(
                    raw_bytes=s_bytes,
                    filename=src_asset.filename,
                    mime_type=src_asset.mime_type,
                    bbox=s_bbox,
                )
            )

        t_bbox = await _lookup_primary_or_indexed_bbox(
            ctx.db, target_asset.id, int(item["target_face_index"])
        )
        sources.append(
            SwapSourcePayload(
                target_face_index=int(item["target_face_index"]),
                target_bbox=t_bbox,
                source_items=src_items,
                source_face_index=pref_src_idx,
            )
        )

    rt = await get_runtime_settings(ctx.db)
    active_provider = requested_provider
    if active_provider == "auto":
        try:
            probe = await ComfyUIClient(rt.lan_comfyui_url, rt.network_mode).probe_capabilities(
                timeout=3.0
            )
            if probe.get("reactor_ready") or probe.get("v2_pro_ready"):
                active_provider = "lan_comfyui"
            else:
                raise RuntimeError(
                    "局域网 3060 ComfyUI 未就绪 ReActor 节点（可手动选 Mock 引擎离线演示）"
                )
        except Exception as exc:
            if isinstance(exc, RuntimeError):
                raise
            raise RuntimeError(
                f"无法连接局域网 3060 ComfyUI ({rt.lan_comfyui_url})，请确认算力机在线或选 Mock 引擎"
            ) from exc

    if active_provider == "local_mock":
        out_bytes, out_mime = await execute_mock_faceswap(
            target_bytes=target_bytes,
            sources=sources,
            progress_cb=ctx.update_progress,
        )
    elif active_provider == "lan_comfyui":
        out_bytes, out_mime = await execute_comfyui_faceswap(
            comfy_url=rt.lan_comfyui_url,
            network_mode=rt.network_mode,
            target_bytes=target_bytes,
            target_filename=target_asset.filename,
            target_mime=target_asset.mime_type,
            sources=sources,
            face_restore_model=restore_model,
            face_restore_visibility=restore_vis,
            codeformer_weight=cf_weight,
            swapper_model=swapper_model,
            likeness_boost=likeness_boost,
            color_match_strength=color_match_strength,
            occlusion_protect=occlusion_protect,
            progress_cb=ctx.update_progress,
        )
    else:
        raise RuntimeError(f"不支持的算力通道：{active_provider}")

    await ctx.update_progress(95, "正在保存高清成图")
    stamped_bytes = apply_ai_provenance_metadata(
        out_bytes, provider_name=active_provider, task_id=ctx.task.id
    )

    result_asset = await create_image_asset_from_bytes(
        ctx.db,
        owner_id=ctx.task.owner_id,
        raw_bytes=stamped_bytes,
        filename=f"swap_{ctx.task.id[:8]}.png",
        mime_type=out_mime,
        detect_faces=False,
        network_mode=rt.network_mode,
    )

    return TaskExecutionResult(
        result_asset_id=result_asset.id,
        provider_name=active_provider,
        output_json={
            "target_asset_id": target_asset.id,
            "target_url": build_media_url(target_asset.id),
            "result_asset_id": result_asset.id,
            "result_url": build_media_url(result_asset.id),
            "width": result_asset.width,
            "height": result_asset.height,
            "mappings_count": len(sources),
            "face_restore_model": restore_model,
        },
    )


def register_faceswap_handlers() -> None:
    register_task_handler(MODULE_NAME, TASK_TYPE_IMAGE_SWAP, handle_image_faceswap_task)
