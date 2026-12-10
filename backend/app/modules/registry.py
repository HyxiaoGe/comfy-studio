from __future__ import annotations

from typing import Any

from app.modules.face_swap.service import register_faceswap_handlers
from app.modules.universe.service import register_universe_handlers


def register_all_module_handlers() -> None:
    register_faceswap_handlers()
    register_universe_handlers()


def list_registered_modules() -> list[dict[str, Any]]:
    return [
        {
            "id": "face_swap",
            "name": "图片 AI 换脸",
            "stage": "active",
            "badge": "MVP",
            "description": "单人/多人合照毫秒级识脸框选，调用内网 3060 V2.3 金字塔无痕换脸",
        },
        {
            "id": "universe",
            "name": "平行宇宙写真",
            "stage": "active",
            "badge": "高可玩",
            "description": "免找底图，10大高反差电影世界与自由脑洞实时生景 + V2.3 无痕锁脸 + 双语台词压制",
        },
        {
            "id": "video_swap",
            "name": "视频 AI 换脸",
            "stage": "planned",
            "badge": "Phase 2",
            "description": "复用同一套公共人物档案与异步队列，支持视频人脸轨迹锁定与时序防抖换脸",
        },
        {
            "id": "short_drama",
            "name": "AI 短剧分镜工坊",
            "stage": "migrating",
            "badge": "待迁回",
            "description": "基于新平台底座重构剧本生成、多角色锁脸抽卡（Takes）、导演 Agent 与成片合成",
        },
    ]
