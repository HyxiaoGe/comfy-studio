from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

NetworkMode = Literal["lan_only", "online"]
LocalityType = Literal["local", "lan", "cloud"]


class RuntimeSettingsRead(BaseModel):
    network_mode: NetworkMode
    lan_comfyui_url: str


class RuntimeSettingsUpdate(BaseModel):
    network_mode: NetworkMode | None = None
    lan_comfyui_url: str | None = None


class ProviderInfo(BaseModel):
    name: str
    display_name: str
    locality: LocalityType
    capabilities: list[str]
    available: bool
    blocked_by_mode: bool = False
    reason: str = ""
    details: dict[str, Any] = Field(default_factory=dict)


class ProvidersStatusResponse(BaseModel):
    network_mode: NetworkMode
    lan_comfyui_url: str
    providers: list[ProviderInfo]


class BBoxNormalized(BaseModel):
    x: float
    y: float
    w: float
    h: float


class DetectedFaceRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    face_index: int
    bbox: BBoxNormalized
    landmarks: list[list[float]] = Field(default_factory=list)
    det_score: float


class MediaAssetRead(BaseModel):
    id: str
    filename: str
    kind: str
    mime_type: str
    width: int
    height: int
    size_bytes: int
    sha256: str
    url: str
    detected_faces: list[DetectedFaceRead] = Field(default_factory=list)
    created_at: datetime


class IdentityCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    description: str = Field(default="", max_length=500)
    primary_asset_id: str
    additional_asset_ids: list[str] = Field(default_factory=list, max_length=4)
    face_index: int = 0


class IdentityRead(BaseModel):
    id: str
    name: str
    description: str
    primary_asset_id: str
    asset_url: str
    reference_asset_ids: list[str] = Field(default_factory=list)
    reference_urls: list[str] = Field(default_factory=list)
    face_index: int
    face_bbox: BBoxNormalized | None = None
    created_at: datetime


class TaskRead(BaseModel):
    id: str
    module: str
    task_type: str
    status: str
    progress: int
    stage_message: str
    network_mode: str
    provider_name: str
    input_json: dict[str, Any]
    output_json: dict[str, Any]
    result_asset_id: str | None = None
    result_url: str | None = None
    error_message: str | None = None
    started_at: datetime | None = None
    finished_at: datetime | None = None
    created_at: datetime


class GalleryPresetItem(BaseModel):
    id: str
    title: str
    subtitle: str
    role: Literal["source", "target"]
    gender: str = ""
    tags: list[str] = Field(default_factory=list)
    width: int
    height: int
    license_label: str
    preview_url: str


class GalleryPresetImportRequest(BaseModel):
    preset_id: str = Field(..., min_length=1, max_length=80)


class OnlineGalleryItem(BaseModel):
    id: str
    title: str
    thumb_url: str
    download_url: str
    fallback_url: str | None = None
    width: int = 0
    height: int = 0
    creator: str = ""
    source: str = ""
    license_label: str = "CC0 免版权"


class OnlineGallerySearchResponse(BaseModel):
    provider: str
    query: str
    translated_query: str
    page: int
    total: int
    items: list[OnlineGalleryItem] = Field(default_factory=list)


class GalleryOnlineImportRequest(BaseModel):
    image_url: str = Field(..., min_length=8, max_length=1000)
    fallback_url: str | None = Field(default=None, max_length=1000)
    title: str = Field(default="royalty_free_portrait", max_length=160)
