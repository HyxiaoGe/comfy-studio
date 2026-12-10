from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import AliasChoices, Field
from pydantic_settings import BaseSettings, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parents[3]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(str(REPO_ROOT / ".env"), ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_env: str = "development"
    default_network_mode: Literal["lan_only", "online"] = "lan_only"
    api_host: str = "0.0.0.0"
    api_port: int = 8000

    # Database: PostgreSQL (Dev/Prod) or Async SQLite (Zero-Docker Local Dev & Tests)
    database_url: str = f"sqlite+aiosqlite:///{(REPO_ROOT / 'data' / 'studio_v3.db').as_posix()}"

    # Redis: ARQ queue + Pub/Sub (empty string falls back to in-process async dispatcher)
    redis_url: str = ""

    # Storage: 's3' (MinIO / Aliyun OSS) or 'local'
    storage_backend: Literal["s3", "local"] = "local"
    local_storage_dir: str = str(REPO_ROOT / "data" / "storage")

    s3_endpoint_url: str = "http://comfy-studio-minio:9000"
    s3_access_key: str = "minioadmin"
    s3_secret_key: str = "minioadmin_change_me"
    s3_bucket_name: str = "studio-media"
    s3_region: str = "us-east-1"

    # LAN Compute Node (e.g., Windows RTX 3060 ComfyUI)
    lan_comfyui_url: str = Field(
        default="http://192.168.1.250:8188",
        validation_alias=AliasChoices("LAN_COMFYUI_URL", "LOCAL_COMFYUI_URL"),
    )

    # Cloud credentials (only accessible when network_mode == 'online')
    deepseek_api_key: str = ""
    dashscope_api_key: str = ""
    pexels_api_key: str = ""
    autodl_api_token: str = ""
    autodl_pro_instance_uuid: str = ""

    @property
    def workflows_dir(self) -> Path:
        return REPO_ROOT / "workflows"

    @property
    def prompts_dir(self) -> Path:
        return REPO_ROOT / "prompts"

    @property
    def models_cache_dir(self) -> Path:
        p = REPO_ROOT / "data" / "models"
        p.mkdir(parents=True, exist_ok=True)
        return p


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
