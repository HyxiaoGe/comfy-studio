from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncGenerator, Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from arq.connections import ArqRedis, RedisSettings, create_pool
from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import StreamingResponse
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import get_current_user, record_credit_transaction
from app.core.config import get_settings
from app.core.database import get_db, get_session_factory
from app.core.events import publish_task_event, subscribe_task_events
from app.core.models import CreditLedger, DetectedFace, Identity, MediaAsset, Task, User, utcnow
from app.core.storage import get_storage
from app.platform.identities import get_identity_reference_ids
from app.platform.media import build_media_url
from app.platform.schemas import TaskRead

router = APIRouter(prefix="/tasks", tags=["platform-tasks"])


@dataclass
class TaskExecutionResult:
    result_asset_id: str | None = None
    output_json: dict[str, Any] | None = None
    provider_name: str | None = None


@dataclass
class TaskExecutionContext:
    task: Task
    db: AsyncSession
    update_progress: Callable[[int, str], Awaitable[None]]


TaskHandlerFn = Callable[[TaskExecutionContext], Awaitable[TaskExecutionResult]]

_TASK_HANDLERS: dict[tuple[str, str], TaskHandlerFn] = {}
_LOCAL_SEMAPHORE = asyncio.Semaphore(2)
_BACKGROUND_TASKS: set[asyncio.Task[None]] = set()
_arq_pool: ArqRedis | None = None


def register_task_handler(module: str, task_type: str, handler: TaskHandlerFn) -> None:
    _TASK_HANDLERS[(module, task_type)] = handler


def serialize_task(task: Task) -> TaskRead:
    return TaskRead(
        id=task.id,
        module=task.module,
        task_type=task.task_type,
        status=task.status,
        progress=task.progress,
        stage_message=task.stage_message,
        network_mode=task.network_mode,
        provider_name=task.provider_name,
        input_json=task.input_json or {},
        output_json=task.output_json or {},
        result_asset_id=task.result_asset_id,
        result_url=build_media_url(task.result_asset_id) if task.result_asset_id else None,
        error_message=task.error_message,
        started_at=task.started_at,
        finished_at=task.finished_at,
        created_at=task.created_at,
    )


async def _get_arq_pool() -> ArqRedis:
    global _arq_pool
    if _arq_pool is None:
        settings = get_settings()
        _arq_pool = await create_pool(RedisSettings.from_dsn(settings.redis_url))
    return _arq_pool


async def create_and_dispatch_task(
    db: AsyncSession,
    *,
    user: User,
    module: str,
    task_type: str,
    network_mode: str,
    provider_name: str,
    input_json: dict[str, Any],
    credit_cost: int = 0,
) -> TaskRead:
    if (module, task_type) not in _TASK_HANDLERS:
        raise RuntimeError(f"未注册任务处理器：{module}.{task_type}")

    task = Task(
        owner_id=user.id,
        module=module,
        task_type=task_type,
        status="queued",
        progress=0,
        stage_message="已加入执行队列",
        network_mode=network_mode,
        provider_name=provider_name,
        input_json=input_json,
        output_json={},
    )
    db.add(task)
    await db.flush()

    await record_credit_transaction(
        db,
        user=user,
        delta=-credit_cost,
        reason=f"{module}.{task_type}:submit",
        idempotency_key=f"task:{task.id}:submit",
        task_id=task.id,
    )
    await db.commit()
    await db.refresh(task)

    dto = serialize_task(task)
    await publish_task_event(task.id, dto.model_dump(mode="json"))

    settings = get_settings()
    if settings.redis_url:
        pool = await _get_arq_pool()
        await pool.enqueue_job("execute_platform_task", task.id)
    else:
        bg = asyncio.create_task(_run_local_guarded(task.id))
        _BACKGROUND_TASKS.add(bg)
        bg.add_done_callback(_BACKGROUND_TASKS.discard)

    return dto


async def _run_local_guarded(task_id: str) -> None:
    async with _LOCAL_SEMAPHORE:
        await run_task_by_id(task_id)


async def run_task_by_id(task_id: str) -> None:
    factory = get_session_factory()
    async with factory() as db:
        task = await db.get(Task, task_id)
        if task is None or task.status not in ("queued", "running"):
            return

        handler = _TASK_HANDLERS.get((task.module, task.task_type))
        if handler is None:
            task.status = "failed"
            task.error_message = f"找不到任务执行器：{task.module}.{task.task_type}"
            task.finished_at = utcnow()
            await db.commit()
            await publish_task_event(task.id, serialize_task(task).model_dump(mode="json"))
            return

        task.status = "running"
        task.progress = max(5, task.progress)
        task.stage_message = "正在准备任务上下文"
        task.started_at = utcnow()
        await db.commit()
        await publish_task_event(task.id, serialize_task(task).model_dump(mode="json"))

        async def _progress_cb(progress: int, stage: str) -> None:
            task.progress = max(0, min(99, int(progress)))
            task.stage_message = stage
            await db.commit()
            await publish_task_event(task.id, serialize_task(task).model_dump(mode="json"))

        try:
            ctx = TaskExecutionContext(task=task, db=db, update_progress=_progress_cb)
            res = await handler(ctx)
            task.status = "succeeded"
            task.progress = 100
            task.stage_message = "生成完成"
            if res.provider_name:
                task.provider_name = res.provider_name
            if res.result_asset_id:
                task.result_asset_id = res.result_asset_id
            if res.output_json:
                task.output_json = res.output_json
            task.finished_at = utcnow()
            await db.commit()
            await db.refresh(task)
            await publish_task_event(task.id, serialize_task(task).model_dump(mode="json"))
        except Exception as exc:  # noqa: BLE001
            await db.rollback()
            task = await db.get(Task, task_id)
            if task is not None:
                task.status = "failed"
                task.stage_message = "执行失败"
                task.error_message = str(exc)
                task.finished_at = utcnow()
                await db.commit()
                await publish_task_event(task.id, serialize_task(task).model_dump(mode="json"))


@router.get("", response_model=list[TaskRead])
async def list_tasks_endpoint(
    module: str | None = Query(default=None),
    limit: int = Query(default=30, ge=1, le=100),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[TaskRead]:
    stmt = select(Task).where(Task.owner_id == user.id)
    if module:
        stmt = stmt.where(Task.module == module)
    stmt = stmt.order_by(Task.created_at.desc()).limit(limit)
    rows = (await db.execute(stmt)).scalars().all()
    return [serialize_task(t) for t in rows]


@router.get("/{task_id}", response_model=TaskRead)
async def get_task_endpoint(
    task_id: str,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> TaskRead:
    task = await db.get(Task, task_id)
    if task is None or task.owner_id != user.id:
        raise HTTPException(status_code=404, detail="任务不存在")
    return serialize_task(task)


@router.delete("/{task_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_task_endpoint(
    task_id: str,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> None:
    task = await db.get(Task, task_id)
    if task is None or task.owner_id != user.id:
        raise HTTPException(status_code=404, detail="任务不存在")

    candidate_assets: set[str] = set()
    if task.result_asset_id:
        candidate_assets.add(task.result_asset_id)
    inp = task.input_json or {}
    if isinstance(inp.get("target_asset_id"), str):
        candidate_assets.add(inp["target_asset_id"])
    if isinstance(inp.get("source_asset_id"), str):
        candidate_assets.add(inp["source_asset_id"])
    for sid in inp.get("source_asset_ids") or []:
        if isinstance(sid, str):
            candidate_assets.add(sid)
    for m in inp.get("mappings") or []:
        if isinstance(m, dict):
            if isinstance(m.get("source_asset_id"), str):
                candidate_assets.add(m["source_asset_id"])
            for sid in m.get("source_asset_ids") or []:
                if isinstance(sid, str):
                    candidate_assets.add(sid)

    await db.execute(delete(CreditLedger).where(CreditLedger.task_id == task.id))
    await db.delete(task)
    await db.flush()

    # Protect assets still referenced by saved Identities or other remaining Tasks
    ident_rows = (
        await db.execute(select(Identity).where(Identity.owner_id == user.id))
    ).scalars().all()
    still_used: set[str] = set()
    for ir in ident_rows:
        still_used.update(get_identity_reference_ids(ir))

    other_tasks = (
        await db.execute(select(Task).where(Task.owner_id == user.id))
    ).scalars().all()
    for ot in other_tasks:
        if ot.result_asset_id:
            still_used.add(ot.result_asset_id)
        oinp = ot.input_json or {}
        if isinstance(oinp.get("target_asset_id"), str):
            still_used.add(oinp["target_asset_id"])
        if isinstance(oinp.get("source_asset_id"), str):
            still_used.add(oinp["source_asset_id"])
        for sid in oinp.get("source_asset_ids") or []:
            if isinstance(sid, str):
                still_used.add(sid)
        for m in oinp.get("mappings") or []:
            if isinstance(m, dict):
                if isinstance(m.get("source_asset_id"), str):
                    still_used.add(m["source_asset_id"])
                for sid in m.get("source_asset_ids") or []:
                    if isinstance(sid, str):
                        still_used.add(sid)

    storage = get_storage()
    for aid in candidate_assets - still_used:
        asset = await db.get(MediaAsset, aid)
        if asset and asset.owner_id == user.id:
            try:
                await storage.delete_object(asset.object_key)
            except Exception:  # noqa: BLE001
                pass
            await db.execute(delete(DetectedFace).where(DetectedFace.media_asset_id == asset.id))
            await db.delete(asset)

    await db.commit()


@router.get("/{task_id}/events")
async def stream_task_events(
    task_id: str,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> StreamingResponse:
    task = await db.get(Task, task_id)
    if task is None or task.owner_id != user.id:
        raise HTTPException(status_code=404, detail="任务不存在")

    initial_snapshot = serialize_task(task).model_dump(mode="json")

    async def _event_generator() -> AsyncGenerator[str, None]:
        yield f"data: {json.dumps(initial_snapshot, ensure_ascii=False)}\n\n"
        if initial_snapshot["status"] in ("succeeded", "failed", "canceled"):
            return

        async for evt in subscribe_task_events(task_id):
            if evt.get("type") == "ping":
                async with get_session_factory()() as poll_db:
                    latest = await poll_db.get(Task, task_id)
                    if latest and latest.status in ("succeeded", "failed", "canceled"):
                        snap = serialize_task(latest).model_dump(mode="json")
                        yield f"data: {json.dumps(snap, ensure_ascii=False)}\n\n"
                        return
                yield ": ping\n\n"
                continue
            yield f"data: {json.dumps(evt, ensure_ascii=False)}\n\n"
            if evt.get("status") in ("succeeded", "failed", "canceled"):
                return

    return StreamingResponse(
        _event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )
