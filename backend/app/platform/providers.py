from __future__ import annotations

import asyncio
import json
import uuid
from collections.abc import Awaitable, Callable
from typing import Any
from urllib.parse import urlencode, urlparse

import httpx
import websockets
from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.database import get_db
from app.core.egress_guard import EgressBlockedError, assert_url_allowed_for_mode
from app.platform.schemas import ProviderInfo, ProvidersStatusResponse
from app.platform.settings import get_runtime_settings

router = APIRouter(prefix="/providers", tags=["platform-providers"])

ProgressCallback = Callable[[int, str], Awaitable[None]]


class ComfyUIClient:
    """Async ComfyUI client with strict network-mode egress guard and capability probing."""

    def __init__(self, base_url: str, network_mode: str) -> None:
        self.base_url = base_url.rstrip("/")
        self.network_mode = network_mode
        assert_url_allowed_for_mode(self.base_url, self.network_mode)

    async def probe_capabilities(self, timeout: float = 4.0) -> dict[str, Any]:
        assert_url_allowed_for_mode(self.base_url, self.network_mode)
        async with httpx.AsyncClient(timeout=timeout) as client:
            stats_resp = await client.get(f"{self.base_url}/system_stats")
            stats_resp.raise_for_status()
            stats = stats_resp.json()

            devices = stats.get("devices") or []
            gpu_name = devices[0].get("name", "Unknown GPU") if devices else "CPU"
            vram_gb = (
                round(float(devices[0].get("vram_total", 0)) / (1024**3), 1) if devices else 0.0
            )
            comfy_ver = stats.get("system", {}).get("comfyui_version", "")

            reactor_ready = False
            v2_pro_ready = False
            swap_models: list[str] = []
            restore_models: list[str] = []
            detectors: list[str] = []

            r_resp = await client.get(f"{self.base_url}/object_info/ReActorFaceSwap")
            if r_resp.status_code == 200:
                r_data = r_resp.json().get("ReActorFaceSwap", {})
                req_inputs = r_data.get("input", {}).get("required", {})
                if req_inputs:
                    reactor_ready = True
                    raw_swap = req_inputs.get("swap_model", [[]])[0]
                    raw_restore = req_inputs.get("face_restore_model", [[]])[0]
                    raw_det = req_inputs.get("facedetection", [[]])[0]
                    swap_models = list(raw_swap) if isinstance(raw_swap, list) else []
                    restore_models = list(raw_restore) if isinstance(raw_restore, list) else []
                    detectors = list(raw_det) if isinstance(raw_det, list) else []

            v2_resp = await client.get(f"{self.base_url}/object_info/StudioFaceFusionProSwap")
            if v2_resp.status_code == 200 and "StudioFaceFusionProSwap" in v2_resp.json():
                v2_pro_ready = True

            return {
                "online": True,
                "comfyui_version": comfy_ver,
                "gpu_name": gpu_name,
                "vram_gb": vram_gb,
                "reactor_ready": reactor_ready,
                "v2_pro_ready": v2_pro_ready,
                "swap_models": swap_models,
                "face_restore_models": restore_models,
                "face_detectors": detectors,
            }

    async def upload_image(self, filename: str, image_bytes: bytes, mime_type: str = "image/png") -> str:
        assert_url_allowed_for_mode(self.base_url, self.network_mode)
        safe_name = f"cs_v3_{uuid.uuid4().hex[:8]}_{filename}"
        async with httpx.AsyncClient(timeout=60.0) as client:
            files = {"image": (safe_name, image_bytes, mime_type)}
            data = {"overwrite": "true", "type": "input"}
            resp = await client.post(f"{self.base_url}/upload/image", files=files, data=data)
            resp.raise_for_status()
            payload = resp.json()
            subfolder = payload.get("subfolder") or ""
            name = payload["name"]
            return f"{subfolder}/{name}" if subfolder else name

    async def cleanup_remote_files(
        self, filenames: list[str], prompt_id: str | None = None
    ) -> int:
        assert_url_allowed_for_mode(self.base_url, self.network_mode)
        deleted = 0
        async with httpx.AsyncClient(timeout=10.0) as http:
            if prompt_id:
                try:
                    await http.post(f"{self.base_url}/history", json={"delete": [prompt_id]})
                except Exception:  # noqa: BLE001
                    pass
            if filenames:
                try:
                    r = await http.post(
                        f"{self.base_url}/studio/cleanup",
                        json={"filenames": filenames, "purge_all": False},
                    )
                    if r.status_code == 200:
                        deleted = int(r.json().get("deleted_files", 0))
                except Exception:  # noqa: BLE001
                    pass
        return deleted

    async def purge_all_studio_traces(self) -> tuple[bool, int]:
        assert_url_allowed_for_mode(self.base_url, self.network_mode)
        deleted = 0
        cleaned = False
        async with httpx.AsyncClient(timeout=10.0) as http:
            try:
                await http.post(f"{self.base_url}/history", json={"clear": True})
                await http.post(
                    f"{self.base_url}/free",
                    json={"unload_models": False, "free_memory": True},
                )
                cleaned = True
            except Exception:  # noqa: BLE001
                pass
            try:
                r = await http.post(
                    f"{self.base_url}/studio/cleanup",
                    json={"filenames": [], "purge_all": True},
                )
                if r.status_code == 200:
                    cleaned = True
                    deleted = int(r.json().get("deleted_files", 0))
            except Exception:  # noqa: BLE001
                pass
        return cleaned, deleted

    async def execute_workflow_for_image(
        self,
        workflow: dict[str, Any],
        *,
        progress_cb: ProgressCallback | None = None,
        timeout_sec: float = 180.0,
    ) -> tuple[bytes, str]:
        assert_url_allowed_for_mode(self.base_url, self.network_mode)
        client_id = str(uuid.uuid4())
        parsed = urlparse(self.base_url)
        ws_scheme = "wss" if parsed.scheme == "https" else "ws"
        ws_url = f"{ws_scheme}://{parsed.netloc}/ws?{urlencode({'clientId': client_id})}"

        async with httpx.AsyncClient(timeout=60.0) as http:
            # Open WS before submitting prompt so we never miss fast 1s executions
            prompt_id: str | None = None
            try:
                async with websockets.connect(ws_url, open_timeout=5.0, close_timeout=2.0) as ws:
                    sub_resp = await http.post(
                        f"{self.base_url}/prompt",
                        json={"prompt": workflow, "client_id": client_id},
                    )
                    sub_resp.raise_for_status()
                    prompt_id = sub_resp.json()["prompt_id"]
                    if progress_cb:
                        await progress_cb(35, "已提交至 3060 ComfyUI，正在加载节点")

                    total_nodes = max(1, len(workflow))
                    visited_nodes: set[str] = set()
                    deadline = asyncio.get_running_loop().time() + timeout_sec

                    while asyncio.get_running_loop().time() < deadline:
                        try:
                            raw_msg = await asyncio.wait_for(ws.recv(), timeout=3.0)
                        except TimeoutError:
                            # Check history in case execution already finished
                            if await self._is_prompt_done(http, prompt_id):
                                break
                            continue

                        if isinstance(raw_msg, bytes):
                            continue
                        evt = json.loads(raw_msg)
                        etype = evt.get("type")
                        edata = evt.get("data") or {}
                        if edata.get("prompt_id") not in (None, prompt_id):
                            continue

                        if etype == "executing":
                            node_id = edata.get("node")
                            if node_id is None:
                                break
                            visited_nodes.add(str(node_id))
                            pct = min(88, 35 + int(len(visited_nodes) / total_nodes * 50))
                            node_title = (
                                workflow.get(str(node_id), {}).get("_meta", {}).get("title")
                                or f"节点 #{node_id}"
                            )
                            if progress_cb:
                                await progress_cb(pct, f"ComfyUI 推理中：{node_title}")
                        elif etype == "progress" and progress_cb:
                            val = int(edata.get("value") or 0)
                            mx = max(1, int(edata.get("max") or 1))
                            pct = min(90, 45 + int(val / mx * 40))
                            await progress_cb(pct, f"采样处理中 ({val}/{mx})")
                        elif etype == "execution_error":
                            err_msg = edata.get("exception_message") or "ComfyUI 执行异常"
                            raise RuntimeError(f"ComfyUI 节点报错：{err_msg}")
            except (OSError, websockets.WebSocketException):
                # Fallback to HTTP polling if WS connection is unavailable
                if prompt_id is None:
                    sub_resp = await http.post(
                        f"{self.base_url}/prompt",
                        json={"prompt": workflow, "client_id": client_id},
                    )
                    sub_resp.raise_for_status()
                    prompt_id = sub_resp.json()["prompt_id"]
                await self._poll_until_done(http, prompt_id, timeout_sec=timeout_sec)

            assert prompt_id is not None
            img_bytes, img_mime, out_fname = await self._download_first_output_image(http, prompt_id)
        await self.cleanup_remote_files([out_fname] if out_fname else [], prompt_id=prompt_id)
        return img_bytes, img_mime

    async def _is_prompt_done(self, http: httpx.AsyncClient, prompt_id: str) -> bool:
        resp = await http.get(f"{self.base_url}/history/{prompt_id}")
        if resp.status_code != 200:
            return False
        hist = resp.json()
        return prompt_id in hist

    async def _poll_until_done(
        self, http: httpx.AsyncClient, prompt_id: str, *, timeout_sec: float
    ) -> None:
        deadline = asyncio.get_running_loop().time() + timeout_sec
        while asyncio.get_running_loop().time() < deadline:
            if await self._is_prompt_done(http, prompt_id):
                return
            await asyncio.sleep(0.6)
        raise TimeoutError(f"等待 ComfyUI 任务 {prompt_id} 超时")

    async def _download_first_output_image(
        self, http: httpx.AsyncClient, prompt_id: str
    ) -> tuple[bytes, str, str]:
        for _ in range(15):
            resp = await http.get(f"{self.base_url}/history/{prompt_id}")
            resp.raise_for_status()
            hist = resp.json().get(prompt_id)
            if hist:
                status_info = hist.get("status") or {}
                if status_info.get("status_str") == "error":
                    raise RuntimeError(f"ComfyUI 执行失败：{status_info}")
                outputs = hist.get("outputs") or {}
                for node_out in outputs.values():
                    images = node_out.get("images") or []
                    if images:
                        img_meta = images[0]
                        fname = img_meta["filename"]
                        params = {
                            "filename": fname,
                            "subfolder": img_meta.get("subfolder", ""),
                            "type": img_meta.get("type", "output"),
                        }
                        dl = await http.get(f"{self.base_url}/view", params=params)
                        dl.raise_for_status()
                        mime = dl.headers.get("content-type", "image/png")
                        return dl.content, mime, fname
            await asyncio.sleep(0.3)
        raise RuntimeError("ComfyUI 已完成执行但未返回输出图片")


@router.get("/status", response_model=ProvidersStatusResponse)
async def get_providers_status(db: AsyncSession = Depends(get_db)) -> ProvidersStatusResponse:
    rt = await get_runtime_settings(db)
    cfg = get_settings()
    providers: list[ProviderInfo] = []

    # 1. LAN ComfyUI (RTX 3060)
    comfy_available = False
    comfy_reason = ""
    comfy_details: dict[str, Any] = {"endpoint": rt.lan_comfyui_url}
    try:
        client = ComfyUIClient(rt.lan_comfyui_url, rt.network_mode)
        probe = await client.probe_capabilities(timeout=3.5)
        comfy_details.update(probe)
        if probe.get("v2_pro_ready") or probe.get("reactor_ready"):
            comfy_available = True
            modes_txt = (
                "V2.3 金字塔无痕引擎已就绪"
                if probe.get("v2_pro_ready")
                else "ReActor 备用换脸引擎已就绪"
            )
            comfy_reason = f"{probe['gpu_name']} ({probe['vram_gb']}GB) · {modes_txt}"
        else:
            comfy_available = False
            comfy_reason = "ComfyUI 在线，但未检测到换脸引擎节点"
    except EgressBlockedError as exc:
        comfy_reason = str(exc)
    except Exception as exc:  # noqa: BLE001
        comfy_reason = f"无法连接 {rt.lan_comfyui_url} ({exc.__class__.__name__})"

    providers.append(
        ProviderInfo(
            name="lan_comfyui",
            display_name="局域网 ComfyUI (RTX 3060)",
            locality="lan",
            capabilities=["face_swap.image", "image.generate", "short_drama.video"],
            available=comfy_available,
            blocked_by_mode=False,
            reason=comfy_reason,
            details=comfy_details,
        )
    )

    # 2. Local Mock Engine (always available offline for dev & automated tests)
    providers.append(
        ProviderInfo(
            name="local_mock",
            display_name="本地联调演示引擎 (Mock)",
            locality="local",
            capabilities=["face_swap.image"],
            available=True,
            blocked_by_mode=False,
            reason="本机零显存秒级预览（用于链路自检与离线调试）",
            details={},
        )
    )

    # 3. Cloud API / AutoDL placeholder (physically gated when network_mode == lan_only)
    cloud_blocked = rt.network_mode == "lan_only"
    has_cloud_key = bool(cfg.dashscope_api_key or cfg.autodl_api_token)
    providers.append(
        ProviderInfo(
            name="cloud_gateway",
            display_name="云端商业 API / AutoDL 4090",
            locality="cloud",
            capabilities=["face_swap.image", "face_swap.video", "short_drama.video"],
            available=(not cloud_blocked) and has_cloud_key,
            blocked_by_mode=cloud_blocked,
            reason=(
                "当前处于「局域网不出网模式」，公网算力已物理熔断"
                if cloud_blocked
                else ("云端凭证已配置，可按需接入" if has_cloud_key else "未配置云端 API 密钥（预留通道）")
            ),
            details={},
        )
    )

    return ProvidersStatusResponse(
        network_mode=rt.network_mode,
        lan_comfyui_url=rt.lan_comfyui_url,
        providers=providers,
    )
