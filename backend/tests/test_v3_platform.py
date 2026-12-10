from __future__ import annotations

import asyncio
import io
from pathlib import Path

import httpx
import pytest
from PIL import Image, ImageDraw

from app.core.config import get_settings
from app.core.database import init_db, reset_db_state
from app.core.egress_guard import EgressBlockedError, assert_url_allowed_for_mode
from app.core.storage import reset_storage_backend
from app.main import create_app
from app.modules.face_swap.workflow_builder import (
    ComfyMappingInput,
    build_facefusion_v2_workflow,
    build_reactor_faceswap_workflow,
)
from app.modules.registry import register_all_module_handlers
from app.modules.universe.workflow_builder import (
    build_flux_kontext_universe_workflow,
    build_universe_comfy_workflow,
)
from app.platform.gallery import translate_portrait_query, validate_allowed_gallery_url


def _make_sample_png(color: tuple[int, int, int], size: tuple[int, int] = (320, 320)) -> bytes:
    img = Image.new("RGB", size, color=color)
    draw = ImageDraw.Draw(img)
    # Draw simple portrait-like oval
    draw.ellipse((90, 60, 230, 240), fill=(240, 210, 190))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def test_egress_guard_blocks_public_in_lan_mode() -> None:
    # Private / LAN / internal service names must pass in lan_only mode
    assert_url_allowed_for_mode("http://127.0.0.1:8188", "lan_only")
    assert_url_allowed_for_mode("http://localhost:8188", "lan_only")
    assert_url_allowed_for_mode("http://192.168.1.250:8188", "lan_only")
    assert_url_allowed_for_mode("http://comfy-studio-minio:9000", "lan_only")

    # Public IP / external URLs must be physically blocked in lan_only mode
    with pytest.raises(EgressBlockedError):
        assert_url_allowed_for_mode("https://8.8.8.8/api", "lan_only")

    # Online mode unlocks public URLs
    assert_url_allowed_for_mode("https://8.8.8.8/api", "online")


def test_facefusion_v2_workflow_builder() -> None:
    wf = build_facefusion_v2_workflow(
        target_comfy_image="target_v2.png",
        mappings=[
            ComfyMappingInput(
                target_face_index=0,
                source_comfy_images=["a1.png", "a2.png", "a3.png"],
                target_bbox={"x": 0.25, "y": 0.15, "w": 0.30, "h": 0.40},
            ),
            ComfyMappingInput(
                target_face_index=1,
                source_comfy_images=["b1.png"],
                target_bbox={"x": 0.62, "y": 0.18, "w": 0.28, "h": 0.38},
            ),
        ],
        swapper_model="hyperswap_1c_256.onnx",
        pixel_boost="512x512",
        likeness_boost=0.64,
        face_restore_model="GPEN-BFR-512.onnx",
        face_restore_visibility=0.65,
        color_match_strength=0.70,
        occlusion_protect=True,
    )
    assert wf["v2_src_0_batch_2"]["class_type"] == "ImageBatch"
    swap0 = wf["v2_pro_swap_0"]
    assert swap0["class_type"] == "StudioFaceFusionProSwap"
    assert swap0["inputs"]["swapper_model"] == "hyperswap_1c_256.onnx"
    assert swap0["inputs"]["pixel_boost"] == "512x512"
    assert swap0["inputs"]["likeness_boost"] == 0.64
    assert swap0["inputs"]["occlusion_protect"] is True
    assert swap0["inputs"]["target_bbox_hint"] == "0.25000,0.15000,0.30000,0.40000"
    swap1 = wf["v2_pro_swap_1"]
    assert swap1["inputs"]["target_image"] == ["v2_pro_swap_0", 0]
    assert wf["save_out"]["inputs"]["images"] == ["v2_pro_swap_1", 0]


def test_universe_chained_workflow_builder() -> None:
    kx_wf = build_flux_kontext_universe_workflow(
        positive_prompt="Place the exact person from the reference image into a movie still",
        source_comfy_image="celeb_elon.png",
        width=960,
        height=720,
        seed=2026,
        steps=13,
    )
    assert kx_wf["unet"]["class_type"] == "UNETLoader"
    assert kx_wf["ref_cond"]["class_type"] == "ReferenceLatent"
    assert kx_wf["save_out"]["inputs"]["images"] == ["decode", 0]

    wf = build_universe_comfy_workflow(
        checkpoint_name="Juggernaut-XL_v9_RunDiffusionPhoto_v2.safetensors",
        positive_prompt="cinematic 1990s Hong Kong neon portrait",
        width=1152,
        height=896,
        seed=1994,
        source_comfy_images=["a1.png", "a2.png"],
        kps_guide_comfy_image="kps.png",
        use_instantid=True,
        use_v2_pro=True,
        likeness_boost=0.68,
    )
    assert wf["ckpt"]["inputs"]["ckpt_name"] == "Juggernaut-XL_v9_RunDiffusionPhoto_v2.safetensors"
    assert wf["iid_apply"]["class_type"] == "ApplyInstantIDAdvanced"
    assert wf["sampler"]["inputs"]["model"] == ["iid_apply", 0]
    assert wf["decode"]["class_type"] == "VAEDecode"
    assert wf["uni_src_batch_1"]["class_type"] == "ImageBatch"
    assert wf["face_lock"]["class_type"] == "StudioFaceFusionProSwap"
    assert wf["face_lock"]["inputs"]["swapper_model"] == "hyperswap_1a_256.onnx"
    assert wf["face_lock"]["inputs"]["target_image"] == ["decode", 0]
    assert wf["save_out"]["inputs"]["images"] == ["face_lock", 0]


def test_multi_face_reactor_workflow_builder() -> None:
    wf = build_reactor_faceswap_workflow(
        target_comfy_image="target_group.png",
        mappings=[
            ComfyMappingInput(
                target_face_index=0,
                source_comfy_images=["alice_1.png", "alice_2.png"],
                source_face_index=0,
            ),
            ComfyMappingInput(
                target_face_index=2, source_comfy_image="bob.png", source_face_index=0
            ),
        ],
        face_restore_model="GPEN-BFR-512.onnx",
        face_restore_visibility=0.9,
        codeformer_weight=0.8,
    )

    assert wf["target_load"]["inputs"]["image"] == "target_group.png"
    assert wf["reactor_opt_0"]["inputs"]["input_faces_order"] == "left-right"
    assert wf["reactor_opt_0"]["inputs"]["input_faces_index"] == "0"
    # Multi-photo source builds blended FACE_MODEL freshly in RAM (send_only MUST be False!)
    assert wf["reactor_blend_0"]["class_type"] == "ReActorBuildFaceModel"
    assert wf["reactor_blend_0"]["inputs"]["save_mode"] is False
    assert wf["reactor_blend_0"]["inputs"]["send_only"] is False
    assert wf["reactor_swap_0"]["inputs"]["face_model"] == ["reactor_blend_0", 0]
    assert wf["reactor_boost_0"]["inputs"]["boost_model"] == "GPEN-BFR-512.onnx"
    # Second swap node chains off the first swap node output
    assert wf["reactor_swap_1"]["inputs"]["input_image"] == ["reactor_swap_0", 0]
    assert wf["reactor_opt_1"]["inputs"]["input_faces_index"] == "2"
    assert wf["save_out"]["inputs"]["images"] == ["reactor_swap_1", 0]


def test_gallery_query_translation_and_ssrf_guard() -> None:
    assert "asian" in translate_portrait_query("亚洲女生")
    assert "woman" in translate_portrait_query("亚洲女生")
    assert "portrait" in translate_portrait_query("商务西装")
    assert "glasses" in translate_portrait_query("glasses")

    # Online mode allows whitelisted HTTPS royalty-free CDNs
    validate_allowed_gallery_url("https://cdn.stocksnap.io/img-thumbs/960w/test.jpg", "online")
    validate_allowed_gallery_url("https://api.openverse.org/v1/images/123/thumb/", "online")

    # lan_only mode blocks external gallery CDNs
    with pytest.raises(EgressBlockedError):
        validate_allowed_gallery_url("https://cdn.stocksnap.io/img-thumbs/960w/test.jpg", "lan_only")

    # Non-HTTPS or untrusted/internal hosts must be rejected even in online mode
    from fastapi import HTTPException

    with pytest.raises(HTTPException):
        validate_allowed_gallery_url("http://cdn.stocksnap.io/test.jpg", "online")
    with pytest.raises(HTTPException):
        validate_allowed_gallery_url("https://192.168.1.11/secret.jpg", "online")
    with pytest.raises(HTTPException):
        validate_allowed_gallery_url("https://evil.example.com/photo.jpg", "online")


@pytest.mark.asyncio
async def test_platform_and_mock_faceswap_e2e(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db_file = tmp_path / "test_v3.db"
    storage_dir = tmp_path / "storage"
    monkeypatch.setenv("DATABASE_URL", f"sqlite+aiosqlite:///{db_file.as_posix()}")
    monkeypatch.setenv("REDIS_URL", "")
    monkeypatch.setenv("STORAGE_BACKEND", "local")
    monkeypatch.setenv("LOCAL_STORAGE_DIR", str(storage_dir))

    get_settings.cache_clear()
    reset_storage_backend()
    await reset_db_state()
    await init_db()
    register_all_module_handlers()

    app = create_app()
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        # 1. Health & Module Catalog
        h = await client.get("/health")
        assert h.status_code == 200
        assert h.json()["status"] == "ok"

        mods = await client.get("/api/v1/modules")
        assert mods.status_code == 200
        assert any(m["id"] == "face_swap" for m in mods.json()["modules"])

        # 2. Settings toggle (lan_only <-> online) and guard against public LAN ComfyUI URL
        s_resp = await client.get("/api/v1/platform/settings")
        assert s_resp.json()["network_mode"] == "lan_only"

        bad_patch = await client.patch(
            "/api/v1/platform/settings",
            json={"lan_comfyui_url": "http://8.8.8.8:8188"},
        )
        assert bad_patch.status_code == 400

        ok_patch = await client.patch(
            "/api/v1/platform/settings",
            json={"network_mode": "online"},
        )
        assert ok_patch.status_code == 200
        assert ok_patch.json()["network_mode"] == "online"

        # Switch back to lan_only
        await client.patch("/api/v1/platform/settings", json={"network_mode": "lan_only"})

        # 2.5 Verify offline gallery works in lan_only while online search/import are physically gated
        presets_resp = await client.get("/api/v1/platform/gallery/presets")
        assert presets_resp.status_code == 200
        presets_list = presets_resp.json()
        if presets_list:
            first_pid = presets_list[0]["id"]
            p_img = await client.get(f"/api/v1/platform/gallery/presets/{first_pid}/image")
            assert p_img.status_code == 200
            p_imp = await client.post(
                "/api/v1/platform/gallery/import-preset",
                json={"preset_id": first_pid},
            )
            assert p_imp.status_code == 200
            assert len(p_imp.json()["detected_faces"]) >= 1

        blocked_search = await client.get("/api/v1/platform/gallery/online/search?q=portrait")
        assert blocked_search.status_code == 403
        blocked_import = await client.post(
            "/api/v1/platform/gallery/online/import",
            json={"image_url": "https://cdn.stocksnap.io/img-thumbs/960w/test.jpg", "title": "t"},
        )
        assert blocked_import.status_code == 403

        # 3. Upload source & target images
        src_png = _make_sample_png((40, 80, 160))
        tgt_png = _make_sample_png((70, 50, 90), size=(480, 360))

        up_src = await client.post(
            "/api/v1/platform/media/upload",
            files={"file": ("source_a.png", src_png, "image/png")},
            data={"detect_faces": "true"},
        )
        assert up_src.status_code == 200
        src_asset = up_src.json()

        up_tgt = await client.post(
            "/api/v1/platform/media/upload",
            files={"file": ("target_b.png", tgt_png, "image/png")},
            data={"detect_faces": "true"},
        )
        assert up_tgt.status_code == 200
        tgt_asset = up_tgt.json()

        # 4. Save source as reusable Identity
        id_resp = await client.post(
            "/api/v1/platform/identities",
            json={
                "name": "测试角色A",
                "description": "单元测试人物分身",
                "primary_asset_id": src_asset["id"],
                "face_index": 0,
            },
        )
        assert id_resp.status_code == 201
        identity = id_resp.json()

        # 5. Submit Face Swap Job (using local_mock driver)
        job_resp = await client.post(
            "/api/v1/modules/face-swap/jobs",
            json={
                "target_asset_id": tgt_asset["id"],
                "mappings": [{"target_face_index": 0, "identity_id": identity["id"]}],
                "provider": "local_mock",
                "face_restore_model": "codeformer-v0.1.0.pth",
                "face_restore_visibility": 0.85,
                "codeformer_weight": 0.5,
            },
        )
        assert job_resp.status_code == 201
        task_id = job_resp.json()["id"]

        # Poll task completion
        final_task = None
        for _ in range(30):
            t_resp = await client.get(f"/api/v1/platform/tasks/{task_id}")
            assert t_resp.status_code == 200
            data = t_resp.json()
            if data["status"] in ("succeeded", "failed"):
                final_task = data
                break
            await asyncio.sleep(0.1)

        assert final_task is not None
        assert final_task["status"] == "succeeded"
        assert final_task["progress"] == 100
        assert final_task["result_url"] is not None

        # 6. Verify output raw image download & ETag caching
        raw_resp = await client.get(final_task["result_url"])
        assert raw_resp.status_code == 200
        assert raw_resp.headers["content-type"].startswith("image/")
        etag = raw_resp.headers["etag"]

        cached_resp = await client.get(
            final_task["result_url"], headers={"If-None-Match": etag}
        )
        assert cached_resp.status_code == 304

        # 6.5 Verify Parallel Universe themes & mock job with cinema letterbox + bilingual subtitle
        th_resp = await client.get("/api/v1/modules/universe/themes")
        assert th_resp.status_code == 200
        assert len(th_resp.json()) >= 10

        uni_resp = await client.post(
            "/api/v1/modules/universe/jobs",
            json={
                "theme_id": "imperial_throne",
                "gender_style": "male",
                "aspect_ratio": "cinema",
                "identity_id": identity["id"],
                "cinema_letterbox": True,
                "enable_subtitle": True,
                "provider": "local_mock",
            },
        )
        assert uni_resp.status_code == 201
        uni_tid = uni_resp.json()["id"]
        uni_done = None
        for _ in range(30):
            ut = (await client.get(f"/api/v1/platform/tasks/{uni_tid}")).json()
            if ut["status"] in ("succeeded", "failed"):
                uni_done = ut
                break
            await asyncio.sleep(0.1)
        assert uni_done is not None and uni_done["status"] == "succeeded"
        assert uni_done["output_json"]["theme_id"] == "imperial_throne"
        assert (await client.get(uni_done["result_url"])).status_code == 200

        # 7. Verify One-Click Privacy Purge preserves saved Identity by default, then wipes all
        purge1 = await client.post(
            "/api/v1/platform/privacy/purge", json={"include_identities": False}
        )
        assert purge1.status_code == 200
        p1 = purge1.json()
        assert p1["deleted_tasks"] == 2
        # target + result (+ imported gallery preset) wiped; source kept for Identity
        assert p1["deleted_assets"] >= 2
        assert len((await client.get("/api/v1/platform/identities")).json()) == 1
        assert (await client.get(final_task["result_url"])).status_code == 404

        purge2 = await client.post(
            "/api/v1/platform/privacy/purge", json={"include_identities": True}
        )
        assert purge2.status_code == 200
        p2 = purge2.json()
        assert p2["deleted_identities"] == 1
        assert p2["deleted_assets"] == 1
        assert len((await client.get("/api/v1/platform/identities")).json()) == 0

    await reset_db_state()
    get_settings.cache_clear()
