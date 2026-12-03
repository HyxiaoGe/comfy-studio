#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""路径与常量。

以下变量会在启动时（server.main → configure_output_paths）按命令行参数重新赋值，
其他模块必须写成 config.OUT_DIR 这样的属性访问，不能 from studio.config import OUT_DIR（会拿到旧值）：
    COMFYUI WORKFLOW_PATH DB_PATH OUT_DIR VIDEO_DIR SUB_VIDEO_CACHE_DIR AUDIO_DIR TTS_DIR COMPOSED_DIR
    ASSETS_DIR ACTOR_DIR SFX_DIR STAGING_DIR
其余常量（工作流路径、前端目录、上限等）不会变，可以直接 import。
"""
import os
import uuid

from core.comfy_client import DEFAULT_SERVER
from core.llm_client import load_dotenv


BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


load_dotenv(os.path.join(BASE_DIR, ".env"))


COMFYUI = DEFAULT_SERVER  # 仅作为 local_comfyui_url 的最低优先级回退；运行时一律走 current_comfy_url()


WORKFLOW_PATH = os.path.join(BASE_DIR, "workflows", "sdxl_image_api.json")


KONTEXT_WORKFLOW_PATH = os.path.join(BASE_DIR, "workflows", "flux_kontext_api.json")


VIDEO_WORKFLOW_PATH = os.path.join(BASE_DIR, "workflows", "minimax_h3_video.json")


REF2V_WORKFLOW_PATH = os.path.join(BASE_DIR, "workflows", "minimax_h3_ref2v.json")


BGM_WORKFLOW_PATH = os.path.join(BASE_DIR, "workflows", "ace_step_bgm_api.json")


WEB_DIST_DIR = os.path.join(BASE_DIR, "web", "dist")


WEB_INDEX_PATH = os.path.join(BASE_DIR, "web", "index.html")


OUT_DIR = os.path.join(BASE_DIR, "outputs", "images")


VIDEO_DIR = os.path.join(BASE_DIR, "outputs", "videos")


SUB_VIDEO_CACHE_DIR = os.path.join(VIDEO_DIR, "_sub_cache")


AUDIO_DIR = os.path.join(BASE_DIR, "outputs", "audio")


TTS_DIR = os.path.join(BASE_DIR, "outputs", "tts")


COMPOSED_DIR = os.path.join(BASE_DIR, "outputs", "composed")


ASSETS_DIR = os.path.join(BASE_DIR, "outputs", "assets")


ACTOR_DIR = os.path.join(ASSETS_DIR, "actors")


SFX_DIR = os.path.join(ASSETS_DIR, "sfx")


STAGING_DIR = os.path.join(ASSETS_DIR, "_staging")


PRESETS_SFX_DIR = os.path.join(BASE_DIR, "presets", "sfx")


ACTOR_TEMPLATES_PATH = os.path.join(BASE_DIR, "presets", "actor_templates.json")


ACTOR_GENRES = ["都市", "古装", "通用", "美剧同人"]


ACTOR_ROLE_TYPES = ["男主", "女主", "反派", "配角", "长辈"]


ACTOR_PROFILE_KEYS = ("genre", "role_type", "gender", "age_group", "appearance", "voice_prompt", "voice_id", "template_id",
                      "art_style", "image_source", "signature_sfx_id")


STAGE_MAX_BYTES = 150 * 1024 * 1024


STAGE_EXTS = (
    ".mp4", ".mov", ".mkv", ".webm", ".m4v",
    ".wav", ".mp3", ".m4a", ".ogg", ".flac", ".aac",
    ".png", ".jpg", ".jpeg", ".webp",
)


DB_PATH = os.path.join(BASE_DIR, "outputs", "studio.db")


CLIENT_ID = str(uuid.uuid4())


DEFAULT_WIDTH = 1344


DEFAULT_HEIGHT = 768


def configure_output_paths(outputs_root):
    """统一设置所有输出 / 资产目录（支持 --outputs-dir 隔离测试环境）。"""
    global OUT_DIR, VIDEO_DIR, SUB_VIDEO_CACHE_DIR, AUDIO_DIR, TTS_DIR, COMPOSED_DIR  # noqa: PLW0603
    global ASSETS_DIR, ACTOR_DIR, SFX_DIR, STAGING_DIR  # noqa: PLW0603
    root = os.path.abspath(outputs_root)
    OUT_DIR = os.path.join(root, "images")
    VIDEO_DIR = os.path.join(root, "videos")
    SUB_VIDEO_CACHE_DIR = os.path.join(VIDEO_DIR, "_sub_cache")
    AUDIO_DIR = os.path.join(root, "audio")
    TTS_DIR = os.path.join(root, "tts")
    COMPOSED_DIR = os.path.join(root, "composed")
    ASSETS_DIR = os.path.join(root, "assets")
    ACTOR_DIR = os.path.join(ASSETS_DIR, "actors")
    SFX_DIR = os.path.join(ASSETS_DIR, "sfx")
    STAGING_DIR = os.path.join(ASSETS_DIR, "_staging")
