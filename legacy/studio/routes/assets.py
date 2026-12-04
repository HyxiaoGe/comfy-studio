#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""剧组资产库：演员、音效、AI 定妆照与音色、素材截取、单镜混音。"""
import email.policy
import json
import mimetypes
import os
import shutil
import tempfile
import time
import urllib.parse
import uuid
from core.asset_library import extract_still_frame, prune_staging
from core.bailian_media import (
    DEFAULT_STYLE,
    PORTRAIT_SIZE,
    STYLE_PRESETS,
    bailian_media_available,
    build_portrait_prompt,
    design_voice,
    generate_images,
    get_bailian_config,
)
from core.ffmpeg_composer import extract_clean_voice_sample, probe_media_info
from studio import config
from studio.assets import (
    adopt_into_actor_dir,
    staging_meta,
    write_staging_meta,
    list_portrait_candidates,
    list_voice_candidates,
    load_actor_templates,
    mix_shot_sfx,
    portrait_source,
    public_actor,
    public_sfx,
)
from studio.common import (
    decode_base64_payload,
    safe_filename,
    sanitize_stem,
    studio_asset_url,
    resolve_ref_image_path,
)
from studio.config import ACTOR_GENRES, ACTOR_PROFILE_KEYS, ACTOR_ROLE_TYPES, STAGE_EXTS, STAGE_MAX_BYTES
from studio.state import get_store
from studio.http_base import delete, get, post


class AssetRoutes:
    @get("/api/actors")
    def _get_actors(self):
        self._json({"actors": [public_actor(a) for a in get_store().list_actors()]})

    @get("/api/actors/portrait-candidates")
    def _get_actors_portrait_candidates(self):
        qs = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
        self._json({"candidates": list_portrait_candidates(
            template_id=(qs.get("template_id") or [""])[0],
            actor_id=(qs.get("actor_id") or [""])[0],
            show_all=(qs.get("all") or ["0"])[0] == "1")})

    @get("/api/actors/voice-candidates")
    def _get_actors_voice_candidates(self):
        qs = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
        self._json({"candidates": list_voice_candidates(
            template_id=(qs.get("template_id") or [""])[0],
            actor_id=(qs.get("actor_id") or [""])[0],
            show_all=(qs.get("all") or ["0"])[0] == "1")})

    @get("/api/actor-templates")
    def _get_actor_templates(self):
        self._json({
            "templates": load_actor_templates(),
            "genres": ACTOR_GENRES,
            "roleTypes": ACTOR_ROLE_TYPES,
            "aiAvailable": bailian_media_available(),
            "artStyles": [{"value": k, "label": v["label"]} for k, v in STYLE_PRESETS.items()],
            "defaultArtStyle": DEFAULT_STYLE,
        })

    @get("/api/sfx")
    def _get_sfx(self):
        self._json({"sfx": [public_sfx(s) for s in get_store().list_sfx()]})

    @delete("/api/actors/", prefix=True)
    def _delete_actors_item(self, rest):
        aid = urllib.parse.unquote(rest)
        if not get_store().delete_actor(aid):
            self._json({"error": "找不到该演员"}, 404)
            return
        self._json({"ok": True})

    @delete("/api/sfx/", prefix=True)
    def _delete_sfx_item(self, rest):
        sid = urllib.parse.unquote(rest)
        st = get_store()
        item = st.get_sfx(sid)
        if item is None or not st.delete_sfx(sid):
            self._json({"error": "找不到该音效"}, 404)
            return
        fn = item.get("filename") or ""
        still_used = any(s.get("filename") == fn for s in st.list_sfx())
        if fn and safe_filename(fn) and not still_used and fn.startswith("sfx_up_"):
            try:
                os.remove(os.path.join(config.SFX_DIR, fn))
            except OSError:
                pass
        self._json({"ok": True})

    @get("/studio-assets/", prefix=True)
    def _serve_studio_asset(self, rest):
        rest = urllib.parse.unquote(rest or "")
        kind, _sep, name = rest.partition("/")
        base = {"actors": config.ACTOR_DIR, "sfx": config.SFX_DIR, "staging": config.STAGING_DIR}.get(kind)
        if not base or not safe_filename(name):
            self._json({"error": "文件名不对"}, 400)
            return
        fpath = os.path.join(base, name)
        if not os.path.isfile(fpath):
            self._json({"error": "找不到文件"}, 404)
            return
        ctype, _enc = mimetypes.guess_type(name)
        if name.lower().endswith(".wav"):
            ctype = "audio/wav"
        self._file(fpath, ctype or "application/octet-stream", support_range=True)

    @post("/api/actors/stage-media")
    def _handle_stage_media(self):
        length = int(self.headers.get("Content-Length") or 0)
        if length <= 0 or length > STAGE_MAX_BYTES:
            self._reject_body(f"文件大小不合法（最大 {STAGE_MAX_BYTES // (1024 * 1024)} MB）", 413 if length > 0 else 400)
            return
        os.makedirs(config.STAGING_DIR, exist_ok=True)
        prune_staging(config.STAGING_DIR)
        ctype = self.headers.get("Content-Type") or ""
        out_name = ""
        out_path = ""
        if ctype.lower().startswith("multipart/form-data"):
            body = self.rfile.read(length)
            head = ("Content-Type: %s\r\nMIME-Version: 1.0\r\n\r\n" % ctype).encode("utf-8", "replace")
            try:
                msg = email.parser.BytesParser(policy=email.policy.HTTP).parsebytes(head + body)
            except Exception:  # noqa: BLE001
                self._json({"error": "multipart 解析失败"}, 400)
                return
            payload = None
            raw_name = ""
            if msg.is_multipart():
                for part in msg.iter_parts():
                    fn = part.get_filename()
                    if fn:
                        raw_name = os.path.basename(fn.strip())
                        payload = part.get_payload(decode=True) or b""
                        break
            if payload is None:
                self._json({"error": "multipart 中没有找到文件字段"}, 400)
                return
            ext = os.path.splitext(raw_name)[1].lower()
            if ext not in STAGE_EXTS:
                self._json({"error": f"不支持的媒体格式：{ext or '未知'}"}, 400)
                return
            out_name = f"stg_{sanitize_stem(raw_name, 'media', 24)}_{uuid.uuid4().hex[:8]}{ext}"
            out_path = os.path.join(config.STAGING_DIR, out_name)
            with open(out_path, "wb") as f:
                f.write(payload)
        else:
            raw_name = urllib.parse.unquote(self.headers.get("X-Filename") or "media.mp4")
            raw_name = os.path.basename(raw_name.strip()) or "media.mp4"
            ext = os.path.splitext(raw_name)[1].lower()
            if ext not in STAGE_EXTS:
                self._reject_body(f"不支持的媒体格式：{ext or '未知'}")
                return
            out_name = f"stg_{sanitize_stem(raw_name, 'media', 24)}_{uuid.uuid4().hex[:8]}{ext}"
            out_path = os.path.join(config.STAGING_DIR, out_name)
            remaining = length
            with open(out_path, "wb") as f:
                while remaining > 0:
                    chunk = self.rfile.read(min(1024 * 1024, remaining))
                    if not chunk:
                        break
                    f.write(chunk)
                    remaining -= len(chunk)
            if remaining > 0:
                try:
                    os.remove(out_path)
                except OSError:
                    pass
                self._reject_body("上传中断，文件不完整")
                return
        info = probe_media_info(out_path)
        self._json({
            "stagedFilename": out_name,
            "mediaUrl": studio_asset_url("staging", out_name),
            "duration": round(float(info.get("duration") or 0.0), 3),
            "width": info.get("width") or 0,
            "height": info.get("height") or 0,
            "hasAudio": bool(info.get("has_audio")),
            "hasVideo": bool(info.get("has_video")),
        })

    @post("/api/actors/extract-from-media")
    def _handle_extract_from_media(self):
        data, err = self._read_json_body()
        if err or not isinstance(data, dict):
            self._json({"error": err or "参数格式不对"}, 400)
            return
        sfn = str(data.get("staged_filename") or "").strip()
        if not safe_filename(sfn):
            self._json({"error": "staged_filename 不合法"}, 400)
            return
        src = os.path.join(config.STAGING_DIR, sfn)
        if not os.path.isfile(src):
            self._json({"error": "临时源文件不存在或已过期，请重新上传"}, 404)
            return
        os.makedirs(config.ACTOR_DIR, exist_ok=True)
        stem = sanitize_stem(sfn.replace("stg_", "", 1), "actor", 20)
        out = {"imageFilename": "", "imageUrl": "", "audioFilename": "", "audioUrl": "", "audioDuration": 0.0}
        try:
            if data.get("extract_frame"):
                img_name = f"actor_img_{stem}_{uuid.uuid4().hex[:8]}.jpg"
                res = extract_still_frame(src, os.path.join(config.ACTOR_DIR, img_name), data.get("frame_sec") or 0.0)
                out.update({
                    "imageFilename": img_name,
                    "imageUrl": studio_asset_url("actors", img_name),
                    "frameSec": res["frame_sec"],
                })
            if data.get("extract_audio"):
                aud_name = f"actor_voice_{stem}_{uuid.uuid4().hex[:8]}.wav"
                res = extract_clean_voice_sample(
                    src,
                    os.path.join(config.ACTOR_DIR, aud_name),
                    start_sec=data.get("audio_start_sec") or 0.0,
                    duration_sec=data.get("audio_duration_sec") or 10.0,
                    denoise=bool(data.get("denoise", True)),
                )
                out.update({
                    "audioFilename": aud_name,
                    "audioUrl": studio_asset_url("actors", aud_name),
                    "audioDuration": res["duration"],
                })
        except Exception as e:  # noqa: BLE001
            self._json({"error": str(e)}, 400)
            return
        if not out["imageFilename"] and not out["audioFilename"]:
            self._json({"error": "请至少选择截取画面或提取原声其中一项"}, 400)
            return
        self._json(out)

    @post("/api/actors/generate-portraits")
    def _handle_generate_portraits(self):
        """百炼千问图像：create=按描述出定妆照候选；edit=保持同一张脸换造型。候选先放 staging，入库时再转正。"""
        data, err = self._read_json_body()
        if err or not isinstance(data, dict):
            self._json({"error": err or "参数格式不对"}, 400)
            return
        if not bailian_media_available():
            self._json({"error": "未配置 DASHSCOPE_API_KEY，无法使用 AI 生成定妆照"}, 400)
            return
        mode = "edit" if data.get("mode") == "edit" else "create"
        text = str(data.get("prompt") or "").strip()
        if not text:
            self._json({"error": "请填写外貌描述或修改要求"}, 400)
            return
        try:
            n = max(1, min(6, int(data.get("n") or 4)))
        except (TypeError, ValueError):
            n = 4
        style = str(data.get("style") or DEFAULT_STYLE)
        if style not in STYLE_PRESETS:
            style = DEFAULT_STYLE
        refs = []
        if mode == "edit":
            ref_fn = str(data.get("ref_image_filename") or "").strip()
            ref_path = resolve_ref_image_path(ref_fn) or (
                os.path.join(config.STAGING_DIR, ref_fn) if safe_filename(ref_fn) and os.path.isfile(os.path.join(config.STAGING_DIR, ref_fn)) else ""
            )
            if not ref_path:
                self._json({"error": "换造型需要先有一张定妆照"}, 400)
                return
            refs = [ref_path]
        prompt, negative = build_portrait_prompt(text, style=style, edit=(mode == "edit"))
        try:
            blobs = generate_images(prompt, n=n, size=PORTRAIT_SIZE, negative_prompt=negative,
                                    seed=data.get("seed") if isinstance(data.get("seed"), int) else None,
                                    ref_image_paths=refs)
        except ValueError as e:
            self._json({"error": str(e)}, 400)
            return
        except Exception as e:  # noqa: BLE001
            self._json({"error": str(e)}, 502)
            return
        os.makedirs(config.STAGING_DIR, exist_ok=True)
        prune_staging(config.STAGING_DIR)
        model = get_bailian_config()["image_model"]
        out = []
        for blob in blobs:
            fn = f"portrait_{uuid.uuid4().hex[:12]}.png"
            with open(os.path.join(config.STAGING_DIR, fn), "wb") as f:
                f.write(blob)
            with open(os.path.join(config.STAGING_DIR, fn + ".json"), "w", encoding="utf-8") as f:
                json.dump({"model": model, "style": style, "mode": mode, "created_at": time.time(),
                           "template_id": str(data.get("template_id") or ""),
                           "actor_id": str(data.get("actor_id") or ""), "prompt": text}, f, ensure_ascii=False)
            out.append({"filename": fn, "url": studio_asset_url("staging", fn), "source": portrait_source(fn)["label"]})
        self._json({"candidates": out, "mode": mode, "style": style, "model": model})

    @post("/api/actors/design-voice")
    def _handle_design_voice(self):
        """百炼音色设计：按文字描述创建原创音色，预览音频直接作为 H3 参考原声。"""
        data, err = self._read_json_body()
        if err or not isinstance(data, dict):
            self._json({"error": err or "参数格式不对"}, 400)
            return
        if not bailian_media_available():
            self._json({"error": "未配置 DASHSCOPE_API_KEY，无法使用音色设计"}, 400)
            return
        try:
            res = design_voice(data.get("voice_prompt"), data.get("preview_text"), prefix="actor")
        except ValueError as e:
            self._json({"error": str(e)}, 400)
            return
        except Exception as e:  # noqa: BLE001
            self._json({"error": str(e)}, 502)
            return
        os.makedirs(config.STAGING_DIR, exist_ok=True)
        fn = f"voice_vd_{uuid.uuid4().hex[:12]}.wav"
        fpath = os.path.join(config.STAGING_DIR, fn)
        with open(fpath, "wb") as f:
            f.write(res["wav"])
        dur = round(float(probe_media_info(fpath).get("duration") or 0.0), 2)
        write_staging_meta(fn, {
            "voice_id": res["voice_id"], "target_model": res["target_model"],
            "voice_prompt": str(data.get("voice_prompt") or ""), "preview_text": str(data.get("preview_text") or ""),
            "template_id": str(data.get("template_id") or ""), "actor_id": str(data.get("actor_id") or ""),
            "created_at": time.time(),
        })
        self._json({
            "audioFilename": fn,
            "audioUrl": studio_asset_url("staging", fn),
            "audioDuration": dur,
            "voiceId": res["voice_id"],
        })

    def _write_base64_asset(self, raw, prefix, allowed_exts, default_ext):
        blob, ext_hint = decode_base64_payload(raw)
        if not blob:
            raise ValueError("上传内容为空")
        if len(blob) > 30 * 1024 * 1024:
            raise ValueError("单个文件不能超过 30MB")
        ext = ext_hint if ext_hint in allowed_exts else default_ext
        fname = f"{prefix}_{uuid.uuid4().hex[:10]}{ext}"
        os.makedirs(config.ACTOR_DIR, exist_ok=True)
        with open(os.path.join(config.ACTOR_DIR, fname), "wb") as f:
            f.write(blob)
        return fname

    @post("/api/actors")
    def _handle_save_actor(self):
        data, err = self._read_json_body()
        if err or not isinstance(data, dict):
            self._json({"error": err or "参数格式不对"}, 400)
            return
        st = get_store()
        aid = str(data.get("id") or "").strip()
        existing = st.get_actor(aid) if aid else None
        name = str(data.get("name") if data.get("name") is not None else (existing or {}).get("name") or "").strip()
        if not name:
            self._json({"error": "请填写演员名字"}, 400)
            return
        img_fn = (existing or {}).get("image_filename") or ""
        aud_fn = (existing or {}).get("audio_filename") or ""
        aud_dur = (existing or {}).get("audio_duration") or 0.0
        try:
            if data.get("image_base64"):
                img_fn = self._write_base64_asset(data["image_base64"], "actor_img", (".png", ".jpg", ".webp"), ".png")
            elif "image_filename" in data:
                req_img = str(data.get("image_filename") or "").strip()
                img_fn = adopt_into_actor_dir(req_img, config.OUT_DIR) if req_img else ""
                if req_img and not img_fn:
                    self._json({"error": f"找不到头像文件：{req_img}"}, 404)
                    return
            if data.get("audio_base64"):
                aud_fn = self._write_base64_asset(data["audio_base64"], "actor_voice", (".wav", ".mp3"), ".wav")
                aud_dur = 0.0
            elif "audio_filename" in data:
                req_aud = str(data.get("audio_filename") or "").strip()
                new_aud = adopt_into_actor_dir(req_aud, config.AUDIO_DIR) if req_aud else ""
                if req_aud and not new_aud:
                    self._json({"error": f"找不到原声文件：{req_aud}"}, 404)
                    return
                if new_aud != aud_fn:
                    aud_dur = 0.0
                aud_fn = new_aud
        except (ValueError, TypeError) as e:
            self._json({"error": f"文件解码失败：{e}"}, 400)
            return
        if data.get("audio_duration") is not None:
            try:
                aud_dur = float(data.get("audio_duration") or 0.0)
            except (TypeError, ValueError):
                pass
        if aud_fn and not aud_dur:
            aud_dur = round(float(probe_media_info(os.path.join(config.ACTOR_DIR, aud_fn)).get("duration") or 0.0), 2)
        profile = {k: (data[k] if data.get(k) is not None else (existing or {}).get(k, "")) for k in ACTOR_PROFILE_KEYS}
        if aud_fn and aud_fn.startswith("voice_vd_") and not profile.get("voice_id"):
            profile["voice_id"] = staging_meta(aud_fn).get("voice_id") or ""
        if img_fn != (existing or {}).get("image_filename"):
            if data.get("image_base64"):
                profile["image_source"] = "本地上传"
            elif img_fn.startswith(("portrait_", "stylecmp_")):
                profile["image_source"] = portrait_source(img_fn)["label"]
            elif img_fn.startswith("actor_img_"):
                profile["image_source"] = "影视片段截帧"
            else:
                profile["image_source"] = data.get("image_source") or "本地上传"
        actor = st.upsert_actor({
            **profile,
            "id": aid,
            "name": name,
            "persona": data.get("persona") if data.get("persona") is not None else (existing or {}).get("persona", ""),
            "image_filename": img_fn,
            "audio_filename": aud_fn,
            "audio_duration": aud_dur if aud_fn else 0.0,
            "tags": data.get("tags") if isinstance(data.get("tags"), list) else (existing or {}).get("tags", []),
        })
        # 入库时把选中的候选图 / 音色归到这个演员名下，之后编辑它时仍能在「最近生成」里看到
        for fn in (img_fn, aud_fn):
            if fn and fn.startswith(("portrait_", "voice_vd_")):
                meta = staging_meta(fn)
                if meta and meta.get("actor_id") != actor["id"]:
                    meta["actor_id"] = actor["id"]
                    write_staging_meta(fn, meta)
        self._json({"actor": public_actor(actor)})

    @post("/api/sfx")
    def _handle_save_sfx(self):
        st = get_store()
        ctype = (self.headers.get("Content-Type") or "").lower()
        if ctype.startswith("application/json"):
            data, err = self._read_json_body()
            if err or not isinstance(data, dict):
                self._json({"error": err or "参数格式不对"}, 400)
                return
            sid = str(data.get("id") or "").strip()
            existing = st.get_sfx(sid) if sid else None
            fn = str(data.get("filename") or (existing or {}).get("filename") or "").strip()
            if not fn or not safe_filename(fn) or not os.path.isfile(os.path.join(config.SFX_DIR, fn)):
                self._json({"error": "找不到音效文件，请先上传 WAV/MP3"}, 404)
                return
            merged = dict(existing or {})
            for k in ("name", "category", "description", "default_volume"):
                if data.get(k) is not None:
                    merged[k] = data[k]
            merged.update({"id": sid, "filename": fn})
            if not merged.get("duration"):
                merged["duration"] = round(float(probe_media_info(os.path.join(config.SFX_DIR, fn)).get("duration") or 0.0), 3)
            self._json({"sfx": public_sfx(st.upsert_sfx(merged))})
            return
        length = int(self.headers.get("Content-Length") or 0)
        if length <= 0 or length > 30 * 1024 * 1024:
            self._reject_body("音效文件大小不合法（最大 30 MB）")
            return
        raw_name = urllib.parse.unquote(self.headers.get("X-Filename") or "sfx.wav")
        raw_name = os.path.basename(raw_name.strip()) or "sfx.wav"
        ext = os.path.splitext(raw_name)[1].lower()
        if ext not in (".wav", ".mp3", ".m4a", ".ogg", ".flac"):
            self._reject_body(f"不支持的音效格式：{ext or '未知'}")
            return
        qs = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
        body = self.rfile.read(length)
        os.makedirs(config.SFX_DIR, exist_ok=True)
        fname = f"sfx_up_{sanitize_stem(raw_name, 'sfx', 24)}_{uuid.uuid4().hex[:8]}{ext}"
        fpath = os.path.join(config.SFX_DIR, fname)
        with open(fpath, "wb") as f:
            f.write(body)
        info = probe_media_info(fpath)
        if not info.get("has_audio") and shutil.which("ffprobe"):
            try:
                os.remove(fpath)
            except OSError:
                pass
            self._json({"error": "文件中没有可用音轨"}, 400)
            return
        try:
            vol = float((qs.get("volume") or ["1.35"])[0])
        except (TypeError, ValueError):
            vol = 1.35
        item = st.upsert_sfx({
            "name": (qs.get("name") or [""])[0].strip() or sanitize_stem(raw_name, "新音效", 24),
            "category": (qs.get("category") or ["prop"])[0].strip() or "prop",
            "description": (qs.get("description") or [""])[0].strip(),
            "filename": fname,
            "duration": round(float(info.get("duration") or 0.0), 3),
            "default_volume": max(0.05, min(4.0, vol)),
        })
        self._json({"sfx": public_sfx(item)})

    @post("/api/shots/mix-sfx")
    def _handle_mix_sfx(self):
        data, err = self._read_json_body()
        if err or not isinstance(data, dict):
            self._json({"error": err or "参数格式不对"}, 400)
            return
        pid = str(data.get("project_id") or "").strip()
        sid = str(data.get("sfx_id") or "").strip()
        if not pid or not sid:
            self._json({"error": "project_id 与 sfx_id 不能为空"}, 400)
            return
        try:
            res = mix_shot_sfx(
                pid,
                sid,
                shot_uid=str(data.get("shot_uid") or "").strip() or None,
                shot_index=data.get("shot_index"),
                mode=data.get("mode") or "auto_avoid_speech",
                timestamps_ms=data.get("timestamps_ms"),
                volume=data.get("volume"),
            )
        except (LookupError, FileNotFoundError) as e:
            self._json({"error": str(e)}, 404)
            return
        except ValueError as e:
            self._json({"error": str(e)}, 400)
            return
        except Exception as e:  # noqa: BLE001
            self._json({"error": f"混音失败：{e}"}, 500)
            return
        self._json(res)

    @post("/api/extract-ref-voice")
    def _handle_extract_ref_voice(self):
        allowed_exts = (".wav", ".mp3", ".m4a", ".ogg", ".flac", ".mp4", ".mov", ".mkv", ".webm")
        max_bytes = 250 * 1024 * 1024
        length = int(self.headers.get("Content-Length") or 0)
        if length <= 0 or length > max_bytes:
            self._json({"error": "媒体文件大小不合法（最大支持 250 MB 片段）"}, 400)
            return
        qs = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
        raw_name = urllib.parse.unquote(self.headers.get("X-Filename") or "voice.wav")
        try:
            raw_name = os.path.basename(raw_name.strip())
        except Exception:  # noqa: BLE001
            raw_name = "voice.wav"
        ext = os.path.splitext(raw_name)[1].lower()
        if ext not in allowed_exts:
            self._json({"error": f"不支持的音视频格式：{ext or '未知'}"}, 400)
            return

        start_raw = (qs.get("start") or [self.headers.get("X-Start") or "0"])[0]
        dur_raw = (qs.get("duration") or [self.headers.get("X-Duration") or "10"])[0]
        denoise_raw = (qs.get("denoise") or [self.headers.get("X-Denoise") or "1"])[0]
        denoise = str(denoise_raw).strip().lower() not in ("0", "false", "no")

        stem = "".join(
            ch for ch in os.path.splitext(raw_name)[0] if ch.isalnum() or ch in ("-", "_")
        )[:24] or "role"
        out_fname = f"ref_voice_{stem}_{uuid.uuid4().hex[:8]}.wav"
        os.makedirs(config.AUDIO_DIR, exist_ok=True)
        out_path = os.path.join(config.AUDIO_DIR, out_fname)

        body = self.rfile.read(length)
        tmp_fd, tmp_src = tempfile.mkstemp(prefix="cs_voice_src_", suffix=ext)
        try:
            with os.fdopen(tmp_fd, "wb") as tf:
                tf.write(body)
            res = extract_clean_voice_sample(
                tmp_src,
                out_path,
                start_sec=start_raw,
                duration_sec=dur_raw,
                denoise=denoise,
            )
            self._json({
                "filename": out_fname,
                "url": f"/audio/{out_fname}",
                "duration": res["duration"],
            })
        except Exception as e:  # noqa: BLE001
            if os.path.exists(out_path):
                try:
                    os.remove(out_path)
                except OSError:
                    pass
            self._json({"error": str(e)}, 400)
        finally:
            if os.path.exists(tmp_src):
                try:
                    os.remove(tmp_src)
                except OSError:
                    pass
