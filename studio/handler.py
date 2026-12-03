#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""HTTP 请求处理器：组合各业务路由 mixin。新增接口请写进 studio/routes/ 对应模块。"""
from studio.http_base import BaseHandler
from studio.routes.agent import AgentRoutes
from studio.routes.assets import AssetRoutes
from studio.routes.gpu import GpuRoutes
from studio.routes.jobs import JobRoutes
from studio.routes.llm import LlmRoutes
from studio.routes.media import MediaRoutes
from studio.routes.projects import ProjectRoutes


class Handler(
    MediaRoutes,
    ProjectRoutes,
    JobRoutes,
    LlmRoutes,
    AssetRoutes,
    AgentRoutes,
    GpuRoutes,
    BaseHandler,
):
    pass
