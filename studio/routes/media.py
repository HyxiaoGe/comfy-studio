#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""前端页面与媒体文件：图片 / 视频 / 音频下发、字幕预览、上传。"""
import mimetypes
import os
import urllib.parse
import uuid
from core.ffmpeg_composer import render_subtitled_video_preview
from studio import config
from studio.common import build_webvtt, safe_filename, resolve_ref_audio_path, resolve_ref_image_path
from studio.config import WEB_DIST_DIR, WEB_INDEX_PATH
from studio.http_base import get, post


class MediaRoutes:
    @get("/")
    @get("/index.html")
    def _get_index(self):
        dist_index = os.path.join(WEB_DIST_DIR, "index.html")
        target = dist_index if os.path.isfile(dist_index) else WEB_INDEX_PATH
        self._file(target, "text/html; charset=utf-8")

    @get("/api/vtt")
    def _get_vtt(self):
        qs = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
        raw_text = (qs.get("text") or [""])[0].strip()
        try:
            dur = max(1.5, min(60.0, float((qs.get("dur") or ["5.2"])[0])))
        except (TypeError, ValueError):
            dur = 5.2
        vtt_body = build_webvtt(raw_text, dur).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/vtt; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(vtt_body)))
        self.end_headers()
        self.wfile.write(vtt_body)

    @get("/api/audio")
    def _get_audio(self):
        os.makedirs(config.AUDIO_DIR, exist_ok=True)
        files = []
        for fn in sorted(os.listdir(config.AUDIO_DIR)):
            fp = os.path.join(config.AUDIO_DIR, fn)
            if os.path.isfile(fp) and fn.lower().endswith((".mp3", ".wav", ".m4a", ".ogg", ".flac")):
                files.append({
                    "filename": fn,
                    "url": f"/audio/{fn}",
                    "size": os.path.getsize(fp),
                })
        self._json({"files": files})

    @get("/audio/", prefix=True)
    def _get_audio_item(self, rest):
        name = rest
        if not safe_filename(name):
            self._json({"error": "文件名不对"}, 400)
            return
        ctype, _enc = mimetypes.guess_type(name)
        a_path = os.path.join(config.AUDIO_DIR, name)
        if not os.path.isfile(a_path):
            a_path = resolve_ref_audio_path(name) or a_path
        self._file(a_path, ctype or "audio/mpeg", support_range=True)

    @get("/tts/", prefix=True)
    def _get_tts_item(self, rest):
        name = rest
        if not safe_filename(name):
            self._json({"error": "文件名不对"}, 400)
            return
        ctype, _enc = mimetypes.guess_type(name)
        self._file(os.path.join(config.TTS_DIR, name), ctype or "audio/wav", support_range=True)

    @get("/results/", prefix=True)
    def _get_results_item(self, rest):
        name = rest
        if not safe_filename(name):
            self._json({"error": "文件名不对"}, 400)
            return
        ctype, _enc = mimetypes.guess_type(name)
        r_path = os.path.join(config.OUT_DIR, name)
        if not os.path.isfile(r_path):
            r_path = resolve_ref_image_path(name) or r_path
        self._file(r_path, ctype or "application/octet-stream")

    @get("/api/subtitled-video/", prefix=True)
    def _get_subtitled_video_item(self, rest):
        name = urllib.parse.unquote(rest)
        if not safe_filename(name):
            self._json({"error": "文件名不对"}, 400)
            return
        src_path = os.path.join(config.VIDEO_DIR, name)
        if not os.path.isfile(src_path):
            self._json({"error": "找不到视频文件"}, 404)
            return
        qs = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
        raw_text = (qs.get("text") or [""])[0].strip()[:400]
        target_path = src_path
        if raw_text:
            try:
                target_path = render_subtitled_video_preview(
                    src_path, raw_text, config.SUB_VIDEO_CACHE_DIR
                )
            except Exception:  # noqa: BLE001
                target_path = src_path
        ctype, _enc = mimetypes.guess_type(name)
        self._file(
            target_path,
            ctype or "video/mp4",
            support_range=True,
        )

    @get("/videos/", prefix=True)
    def _get_videos_item(self, rest):
        name = rest
        if not safe_filename(name):
            self._json({"error": "文件名不对"}, 400)
            return
        ctype, _enc = mimetypes.guess_type(name)
        self._file(
            os.path.join(config.VIDEO_DIR, name),
            ctype or "video/mp4",
            support_range=True,
        )

    @get("/composed/", prefix=True)
    def _get_composed_item(self, rest):
        name = rest
        if not safe_filename(name):
            self._json({"error": "文件名不对"}, 400)
            return
        ctype, _enc = mimetypes.guess_type(name)
        self._file(
            os.path.join(config.COMPOSED_DIR, name),
            ctype or "video/mp4",
            support_range=True,
        )

    @post("/api/upload-audio")
    def _post_upload_audio(self):
        self._handle_upload_binary(config.AUDIO_DIR, (".mp3", ".wav", ".m4a", ".ogg", ".flac"), 30 * 1024 * 1024, "/audio/")

    @post("/api/upload-image")
    def _post_upload_image(self):
        self._handle_upload_binary(config.OUT_DIR, (".png", ".jpg", ".jpeg", ".webp"), 20 * 1024 * 1024, "/results/")

    def _handle_upload_binary(self, target_dir, allowed_exts, max_bytes, url_prefix):
        length = int(self.headers.get("Content-Length") or 0)
        if length <= 0 or length > max_bytes:
            self._json({"error": f"文件大小不合法（最大 {max_bytes // (1024 * 1024)} MB）"}, 400)
            return
        raw_name = self.headers.get("X-Filename") or "upload"
        try:
            raw_name = os.path.basename(raw_name.strip())
        except Exception:  # noqa: BLE001
            raw_name = "upload"
        ext = os.path.splitext(raw_name)[1].lower()
        if ext not in allowed_exts:
            self._json({"error": f"不支持的文件格式：{ext or '未知'}"}, 400)
            return
        stem = "".join(ch for ch in os.path.splitext(raw_name)[0] if ch.isalnum() or ch in ("-", "_"))[:32] or "file"
        fname = f"{stem}_{uuid.uuid4().hex[:8]}{ext}"
        os.makedirs(target_dir, exist_ok=True)
        body = self.rfile.read(length)
        with open(os.path.join(target_dir, fname), "wb") as f:
            f.write(body)
        self._json({"filename": fname, "url": f"{url_prefix}{fname}", "size": len(body)})
