from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import get_current_user
from app.core.database import get_db
from app.core.models import CreditLedger, DetectedFace, Identity, MediaAsset, Task, User
from app.core.storage import get_storage
from app.platform.identities import get_identity_reference_ids
from app.platform.providers import ComfyUIClient
from app.platform.settings import get_runtime_settings

router = APIRouter(prefix="/privacy", tags=["platform-privacy"])


class PrivacyPurgeRequest(BaseModel):
    include_identities: bool = False


class PrivacyPurgeResponse(BaseModel):
    deleted_tasks: int
    deleted_assets: int
    deleted_identities: int
    remote_comfy_cleaned: bool
    remote_deleted_files: int


@router.post("/purge", response_model=PrivacyPurgeResponse)
async def purge_workspace_traces(
    body: PrivacyPurgeRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> PrivacyPurgeResponse:
    """
    One-click thorough privacy wipe:
    1. Deletes all task records & credit ledger entries for the user.
    2. Deletes uploaded/generated media files from storage + DB (keeping Identities unless requested).
    3. Instructs LAN 3060 ComfyUI to clear history, free memory, and unlink studio temp/output files.
    """
    deleted_identities = 0
    protected_asset_ids: set[str] = set()

    ident_rows = (
        await db.execute(select(Identity).where(Identity.owner_id == user.id))
    ).scalars().all()

    if body.include_identities:
        deleted_identities = len(ident_rows)
        await db.execute(delete(Identity).where(Identity.owner_id == user.id))
    else:
        for row in ident_rows:
            protected_asset_ids.update(get_identity_reference_ids(row))

    task_rows = (
        await db.execute(select(Task).where(Task.owner_id == user.id))
    ).scalars().all()
    deleted_tasks = len(task_rows)

    await db.execute(delete(CreditLedger).where(CreditLedger.user_id == user.id))
    await db.execute(delete(Task).where(Task.owner_id == user.id))
    await db.flush()

    asset_rows = (
        await db.execute(select(MediaAsset).where(MediaAsset.owner_id == user.id))
    ).scalars().all()

    storage = get_storage()
    deleted_assets = 0
    for asset in asset_rows:
        if asset.id in protected_asset_ids:
            continue
        try:
            await storage.delete_object(asset.object_key)
        except Exception:  # noqa: BLE001
            pass
        await db.execute(delete(DetectedFace).where(DetectedFace.media_asset_id == asset.id))
        await db.delete(asset)
        deleted_assets += 1

    await db.commit()

    rt = await get_runtime_settings(db)
    remote_cleaned = False
    remote_deleted = 0
    try:
        comfy = ComfyUIClient(rt.lan_comfyui_url, rt.network_mode)
        remote_cleaned, remote_deleted = await comfy.purge_all_studio_traces()
    except Exception:  # noqa: BLE001
        pass

    return PrivacyPurgeResponse(
        deleted_tasks=deleted_tasks,
        deleted_assets=deleted_assets,
        deleted_identities=deleted_identities,
        remote_comfy_cleaned=remote_cleaned,
        remote_deleted_files=remote_deleted,
    )
