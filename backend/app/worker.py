"""ARQ Redis Worker entrypoint for distributed async task consumption."""
from __future__ import annotations

from typing import Any, ClassVar

from arq.connections import RedisSettings

from app.core.config import get_settings
from app.core.database import init_db
from app.modules.registry import register_all_module_handlers
from app.platform.tasks import run_task_by_id


async def execute_platform_task(ctx: dict[str, Any], task_id: str) -> None:
    del ctx
    await run_task_by_id(task_id)


async def startup(ctx: dict[str, Any]) -> None:
    del ctx
    if get_settings().database_url.startswith("sqlite"):
        await init_db()
    register_all_module_handlers()


class WorkerSettings:
    functions: ClassVar[list[Any]] = [execute_platform_task]
    on_startup = startup
    max_jobs = 2
    job_timeout = 600
    redis_settings = RedisSettings.from_dsn(
        get_settings().redis_url or "redis://localhost:6379/0"
    )
