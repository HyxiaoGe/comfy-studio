"""Comfy Studio V3 Privacy Janitor endpoint for wiping temporary files & in-RAM face embeddings."""
from __future__ import annotations

import os
import sys
from pathlib import Path

from aiohttp import web
import folder_paths
from server import PromptServer

SAFE_PREFIXES = ("cs_v3_", "comfy_studio_", "target_", "src_")
NODE_CLASS_MAPPINGS = {}
NODE_DISPLAY_NAME_MAPPINGS = {}


def _clear_ram_face_caches() -> None:
    for mod in list(sys.modules.values()):
        if mod is None:
            continue
        for attr in (
            "BLENDED_FACE_MODEL",
            "LAST_FACE_MODEL",
            "SOURCE_FACES",
            "SOURCE_IMAGE_HASH",
            "TARGET_FACES",
            "TARGET_IMAGE_HASH",
        ):
            if hasattr(mod, attr):
                try:
                    setattr(mod, attr, None)
                except Exception:
                    pass
        for list_attr in ("TARGET_FACES_LIST", "TARGET_IMAGE_LIST_HASH"):
            if hasattr(mod, list_attr):
                try:
                    setattr(mod, list_attr, [])
                except Exception:
                    pass


def _safe_unlink(base_dir: str, filename: str) -> bool:
    clean_name = os.path.basename(filename)
    if not clean_name or clean_name != filename:
        return False
    if not clean_name.startswith(SAFE_PREFIXES):
        return False
    target = Path(base_dir) / clean_name
    if target.is_file():
        try:
            target.unlink()
            return True
        except OSError:
            return False
    return False


@PromptServer.instance.routes.post("/studio/cleanup")
async def studio_cleanup_handler(request: web.Request) -> web.Response:
    try:
        body = await request.json()
    except Exception:
        body = {}

    filenames = body.get("filenames") or []
    purge_all = bool(body.get("purge_all", False))

    _clear_ram_face_caches()

    dirs = [
        folder_paths.get_input_directory(),
        folder_paths.get_output_directory(),
        folder_paths.get_temp_directory(),
    ]

    deleted_count = 0

    for fname in filenames:
        if isinstance(fname, str):
            for d in dirs:
                if _safe_unlink(d, fname):
                    deleted_count += 1

    if purge_all:
        for d in dirs:
            p = Path(d)
            if not p.is_dir():
                continue
            for child in p.iterdir():
                if child.is_file() and child.name.startswith(SAFE_PREFIXES):
                    try:
                        child.unlink()
                        deleted_count += 1
                    except OSError:
                        pass

    return web.json_response({"status": "ok", "deleted_files": deleted_count, "ram_cleared": True})
