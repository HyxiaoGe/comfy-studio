from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import get_current_user
from app.core.database import get_db
from app.core.models import User
from app.modules.universe.schemas import SubtitleLine, UniverseJobCreate, UniverseThemeRead
from app.modules.universe.service import submit_universe_job
from app.modules.universe.themes import UNIVERSE_THEMES
from app.platform.schemas import TaskRead

router = APIRouter(prefix="/universe", tags=["module-universe"])


@router.get("/themes", response_model=list[UniverseThemeRead])
async def list_universe_themes() -> list[UniverseThemeRead]:
    return [
        UniverseThemeRead(
            id=t["id"],
            title=t["title"],
            subtitle=t["subtitle"],
            category=t["category"],
            badge=t["badge"],
            accent=t["accent"],
            default_aspect=t["default_aspect"],
            sample_subtitles=[
                SubtitleLine(zh=s.get("zh", ""), en=s.get("en", "")) for s in (t.get("subtitles") or [])
            ],
        )
        for t in UNIVERSE_THEMES
    ]


@router.post("/jobs", response_model=TaskRead, status_code=status.HTTP_201_CREATED)
async def create_universe_job_endpoint(
    body: UniverseJobCreate,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> TaskRead:
    try:
        return await submit_universe_job(db, user, body)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
