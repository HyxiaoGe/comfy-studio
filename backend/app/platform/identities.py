from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import get_current_user
from app.core.database import get_db
from app.core.models import DetectedFace, Identity, MediaAsset, User
from app.platform.media import build_media_url
from app.platform.schemas import BBoxNormalized, IdentityCreate, IdentityRead

router = APIRouter(prefix="/identities", tags=["platform-identities"])


def get_identity_reference_ids(row: Identity) -> list[str]:
    meta_ids = (row.extra_meta_json or {}).get("reference_asset_ids")
    if isinstance(meta_ids, list) and meta_ids:
        deduped: list[str] = []
        for aid in [row.primary_asset_id, *[str(x) for x in meta_ids]]:
            if aid and aid not in deduped:
                deduped.append(aid)
        return deduped[:5]
    return [row.primary_asset_id]


def _serialize_identity(row: Identity) -> IdentityRead:
    bbox = BBoxNormalized(**row.face_bbox_json) if row.face_bbox_json else None
    ref_ids = get_identity_reference_ids(row)
    return IdentityRead(
        id=row.id,
        name=row.name,
        description=row.description,
        primary_asset_id=row.primary_asset_id,
        asset_url=build_media_url(row.primary_asset_id),
        reference_asset_ids=ref_ids,
        reference_urls=[build_media_url(aid) for aid in ref_ids],
        face_index=row.face_index,
        face_bbox=bbox,
        created_at=row.created_at,
    )


@router.get("", response_model=list[IdentityRead])
async def list_identities(
    user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)
) -> list[IdentityRead]:
    res = await db.execute(
        select(Identity)
        .where(Identity.owner_id == user.id)
        .order_by(Identity.created_at.desc())
    )
    return [_serialize_identity(item) for item in res.scalars().all()]


@router.post("", response_model=IdentityRead, status_code=status.HTTP_201_CREATED)
async def create_identity(
    body: IdentityCreate,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> IdentityRead:
    asset = await db.get(MediaAsset, body.primary_asset_id)
    if asset is None:
        raise HTTPException(status_code=404, detail="关联的源脸媒体资源不存在")

    face_res = await db.execute(
        select(DetectedFace).where(
            DetectedFace.media_asset_id == asset.id,
            DetectedFace.face_index == body.face_index,
        )
    )
    detected = face_res.scalar_one_or_none()
    bbox_json = detected.bbox_json if detected else None

    all_ref_ids: list[str] = [asset.id]
    for extra_id in body.additional_asset_ids:
        if extra_id not in all_ref_ids:
            extra_asset = await db.get(MediaAsset, extra_id)
            if extra_asset is None:
                raise HTTPException(status_code=404, detail=f"附加源脸资源不存在：{extra_id}")
            all_ref_ids.append(extra_id)

    identity = Identity(
        owner_id=user.id,
        name=body.name.strip(),
        description=body.description.strip(),
        primary_asset_id=asset.id,
        face_index=body.face_index,
        face_bbox_json=bbox_json,
        extra_meta_json={"reference_asset_ids": all_ref_ids[:5]},
    )
    db.add(identity)
    await db.commit()
    await db.refresh(identity)
    return _serialize_identity(identity)


@router.delete("/{identity_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_identity(
    identity_id: str,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> None:
    identity = await db.get(Identity, identity_id)
    if identity is None or identity.owner_id != user.id:
        raise HTTPException(status_code=404, detail="人物档案不存在")
    await db.delete(identity)
    await db.commit()
