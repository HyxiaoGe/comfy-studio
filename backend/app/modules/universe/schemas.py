from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

GenderStyle = Literal["female", "male"]
AspectChoice = Literal["cinema", "portrait"]
ProviderChoice = Literal["auto", "lan_comfyui", "local_mock"]


class SubtitleLine(BaseModel):
    zh: str
    en: str = ""


class UniverseThemeRead(BaseModel):
    id: str
    title: str
    subtitle: str
    category: str
    badge: str
    accent: str
    default_aspect: AspectChoice
    sample_subtitles: list[SubtitleLine]


class UniverseJobCreate(BaseModel):
    theme_id: str = Field(default="hk_90s_cinema", max_length=80)
    custom_prompt: str = Field(default="", max_length=400)
    gender_style: GenderStyle = "female"
    aspect_ratio: AspectChoice = "cinema"

    identity_id: str | None = None
    source_asset_id: str | None = None
    source_asset_ids: list[str] = Field(default_factory=list, max_length=5)

    cinema_letterbox: bool = True
    enable_subtitle: bool = True
    custom_subtitle_zh: str = Field(default="", max_length=120)
    custom_subtitle_en: str = Field(default="", max_length=160)

    likeness_boost: float = Field(default=0.56, ge=0.45, le=0.85)
    seed: int | None = None
    provider: ProviderChoice = "auto"
