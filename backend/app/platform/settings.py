from __future__ import annotations

from urllib.parse import urlparse

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.database import get_db
from app.core.egress_guard import is_private_or_internal_host
from app.core.models import SystemSetting
from app.platform.schemas import NetworkMode, RuntimeSettingsRead, RuntimeSettingsUpdate

router = APIRouter(prefix="/settings", tags=["platform-settings"])

SETTINGS_KEY = "runtime_config"


async def get_runtime_settings(db: AsyncSession) -> RuntimeSettingsRead:
    defaults = get_settings()
    row = await db.get(SystemSetting, SETTINGS_KEY)
    data = row.value_json if row else {}
    mode: NetworkMode = data.get("network_mode") or defaults.default_network_mode
    if mode not in ("lan_only", "online"):
        mode = "lan_only"
    comfy_url = (data.get("lan_comfyui_url") or defaults.lan_comfyui_url).strip().rstrip("/")
    return RuntimeSettingsRead(network_mode=mode, lan_comfyui_url=comfy_url)


async def update_runtime_settings(
    db: AsyncSession, patch: RuntimeSettingsUpdate
) -> RuntimeSettingsRead:
    current = await get_runtime_settings(db)
    new_mode = patch.network_mode if patch.network_mode is not None else current.network_mode
    new_comfy = (
        patch.lan_comfyui_url.strip().rstrip("/")
        if patch.lan_comfyui_url is not None
        else current.lan_comfyui_url
    )

    if patch.lan_comfyui_url is not None:
        parsed = urlparse(new_comfy)
        if parsed.scheme not in ("http", "https") or not parsed.hostname:
            raise HTTPException(status_code=400, detail="无效的局域网 ComfyUI 地址格式")
        if not is_private_or_internal_host(parsed.hostname):
            raise HTTPException(
                status_code=400,
                detail="LAN ComfyUI 地址必须属于局域网私网段或本机回环地址",
            )

    row = await db.get(SystemSetting, SETTINGS_KEY)
    payload = {"network_mode": new_mode, "lan_comfyui_url": new_comfy}
    if row is None:
        row = SystemSetting(key=SETTINGS_KEY, value_json=payload)
        db.add(row)
    else:
        row.value_json = payload
    await db.commit()
    return RuntimeSettingsRead(network_mode=new_mode, lan_comfyui_url=new_comfy)


@router.get("", response_model=RuntimeSettingsRead)
async def read_settings_endpoint(db: AsyncSession = Depends(get_db)) -> RuntimeSettingsRead:
    return await get_runtime_settings(db)


@router.patch("", response_model=RuntimeSettingsRead)
async def patch_settings_endpoint(
    body: RuntimeSettingsUpdate, db: AsyncSession = Depends(get_db)
) -> RuntimeSettingsRead:
    return await update_runtime_settings(db, body)
