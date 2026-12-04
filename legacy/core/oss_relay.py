#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
阿里云 OSS 中转（纯标准库）：绕开 AutoDL SSH 入口的限速，用预签名 URL 在云端与 dev 之间传大文件。

- 密钥只存在 dev（.env），云端实例只拿到几分钟有效的预签名 URL
- 签名采用 OSS V1 预签名（HMAC-SHA1，query 参数 OSSAccessKeyId / Expires / Signature）
- 未配置或任一步失败时由调用方回退到原有 SSH 隧道下载
"""

import base64
import hashlib
import hmac
import os
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid

RELAY_PREFIX = "comfy-relay"
REMOTE_COMFY = "http://127.0.0.1:8188"


def _q(s):
    return "'" + str(s).replace("'", "'\"'\"'") + "'"


def iter_output_files(entry, media_keys):
    """与 comfy_client.download_outputs 相同的 history 输出解析：yield (filename, subfolder, type)。"""
    for _nid, node_out in ((entry or {}).get("outputs") or {}).items():
        for key in media_keys:
            for item in node_out.get(key) or []:
                if item.get("filename"):
                    yield item["filename"], item.get("subfolder") or "", item.get("type") or "output"


def relay_download_outputs(remote_exec, entry, out_dir, file_id, media_keys=("videos", "gifs", "images"),
                           progress_cb=None, stage_cb=None, cfg=None):
    """
    云端 → OSS → dev：远程让实例从本机 ComfyUI 取文件并 PUT 到预签名 URL，dev 再从 OSS 下载。
    remote_exec(cmd, timeout) -> (rc, stdout, stderr)。任一步失败抛异常，由调用方回退隧道下载。
    """
    cfg = cfg or get_oss_config()
    os.makedirs(out_dir, exist_ok=True)
    for old_ext in (".mp4", ".webm", ".gif", ".png", ".jpg", ".webp", ".mp3", ".flac", ".wav"):
        old_path = os.path.join(out_dir, file_id + old_ext)
        if os.path.exists(old_path):
            os.remove(old_path)
    saved = []
    for filename, subfolder, ftype in iter_output_files(entry, media_keys):
        ext = os.path.splitext(filename)[1] or ".mp4"
        ctype = "video/mp4" if ext.lower() == ".mp4" else "application/octet-stream"
        key = new_relay_key(file_id + ext)
        put = presign_url("PUT", key, content_type=ctype, cfg=cfg)
        view = REMOTE_COMFY + "/view?" + urllib.parse.urlencode(
            {"filename": filename, "subfolder": subfolder, "type": ftype})
        cmd = (
            f'f=$(mktemp) && curl -sf --max-time 120 -o "$f" {_q(view)} && '
            f'curl -sf --max-time 240 -o /dev/null -T "$f" -H {_q("Content-Type: " + ctype)} {_q(put)}; '
            'rc=$?; rm -f "$f"; exit $rc'
        )
        if stage_cb:
            stage_cb("relaying")
        rc, _out, err = remote_exec(cmd, 300)
        if rc != 0:
            delete_object(key, cfg=cfg)
            raise RuntimeError(f"云端上传 OSS 失败（rc={rc}）：{(err or '').strip()[-200:]}")
        local = os.path.join(out_dir, file_id + ext)
        n = 2
        while os.path.exists(local):
            local = os.path.join(out_dir, "%s_%d%s" % (file_id, n, ext))
            n += 1
        try:
            download_to(key, local, progress_cb=progress_cb, cfg=cfg)
        finally:
            delete_object(key, cfg=cfg)
        saved.append(local)
    if not saved:
        raise RuntimeError("任务完成但 history 里没有输出文件")
    return saved


def relay_upload_input(remote_exec, local_path, cfg=None):
    """dev → OSS → 云端：上传参考图 / 原声到云端 ComfyUI input 目录，返回 ComfyUI 文件标识。"""
    import json as _json
    cfg = cfg or get_oss_config()
    filename = os.path.basename(local_path)
    safe_name = "".join(ch for ch in filename if ch.isalnum() or ch in "._-") or "upload.bin"
    key = new_relay_key(safe_name)
    with open(local_path, "rb") as f:
        put_bytes(key, f.read(), "application/octet-stream", cfg=cfg)
    try:
        get = presign_url("GET", key, cfg=cfg)
        cmd = (
            f'd=$(mktemp -d) && curl -sf --max-time 120 -o "$d/{safe_name}" {_q(get)} && '
            f'curl -sf --max-time 120 -F "image=@$d/{safe_name}" -F type=input -F overwrite=true '
            f'{_q(REMOTE_COMFY + "/upload/image")}; rc=$?; rm -rf "$d"; exit $rc'
        )
        rc, out, err = remote_exec(cmd, 300)
    finally:
        delete_object(key, cfg=cfg)
    if rc != 0:
        raise RuntimeError(f"云端从 OSS 拉取参考素材失败（rc={rc}）：{(err or '').strip()[-200:]}")
    res = _json.loads((out or "").strip().splitlines()[-1])
    name = res.get("name") or safe_name
    sub = (res.get("subfolder") or "").strip("/")
    return f"{sub}/{name}" if sub else name


def get_oss_config(env=None):
    e = env if env is not None else os.environ
    key_id = (e.get("ALIYUN_ACCESS_KEY_ID") or "").strip()
    secret = (e.get("ALIYUN_ACCESS_KEY_SECRET") or "").strip()
    endpoint = (e.get("OSS_ENDPOINT") or "").strip().rstrip("/")
    bucket_raw = (e.get("OSS_BUCKET") or "").strip()
    use_ssl = str(e.get("OSS_USE_SSL") or "true").strip().lower() not in ("0", "false", "no", "off")
    host = endpoint.split("://", 1)[-1]
    return {
        "access_key_id": key_id,
        "access_key_secret": secret,
        "endpoint_host": host,
        "region": (e.get("OSS_REGION") or "").strip(),
        # OSS Bucket 名只允许小写字母、数字和短横线
        "bucket": bucket_raw.lower(),
        "bucket_raw": bucket_raw,
        "scheme": "https" if use_ssl else "http",
        "configured": bool(key_id and secret and host and bucket_raw),
        "enabled": str(e.get("OSS_RELAY_ENABLED") or "true").strip().lower() not in ("0", "false", "no", "off"),
    }


def oss_relay_available(env=None):
    cfg = get_oss_config(env)
    return cfg["configured"] and cfg["enabled"]


def new_relay_key(filename):
    safe = "".join(ch for ch in os.path.basename(filename or "file") if ch.isalnum() or ch in "._-")[:80] or "file"
    day = time.strftime("%Y%m%d")
    return f"{RELAY_PREFIX}/{day}/{uuid.uuid4().hex[:12]}_{safe}"


def presign_url(method, key, expires_in=900, content_type="", cfg=None, now=None):
    cfg = cfg or get_oss_config()
    if not cfg["configured"]:
        raise RuntimeError("未配置阿里云 OSS（ALIYUN_ACCESS_KEY_ID / SECRET / OSS_ENDPOINT / OSS_BUCKET）")
    expires = int(now if now is not None else time.time()) + int(expires_in)
    resource = f"/{cfg['bucket']}/{key}"
    string_to_sign = f"{method.upper()}\n\n{content_type}\n{expires}\n{resource}"
    sig = base64.b64encode(
        hmac.new(cfg["access_key_secret"].encode(), string_to_sign.encode("utf-8"), hashlib.sha1).digest()
    ).decode()
    qs = urllib.parse.urlencode({"OSSAccessKeyId": cfg["access_key_id"], "Expires": expires, "Signature": sig})
    path = urllib.parse.quote(key, safe="/")
    return f"{cfg['scheme']}://{cfg['bucket']}.{cfg['endpoint_host']}/{path}?{qs}"


def _request(method, url, data=None, headers=None, timeout=60):
    req = urllib.request.Request(url, data=data, method=method, headers=dict(headers or {}))
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, resp.read()
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", "replace")
        raise RuntimeError(f"OSS {method} HTTP {e.code}：{body[:300]}") from e


def put_bytes(key, data, content_type="application/octet-stream", cfg=None):
    url = presign_url("PUT", key, content_type=content_type, cfg=cfg)
    return _request("PUT", url, data=data, headers={"Content-Type": content_type})[0]


def delete_object(key, cfg=None):
    try:
        _request("DELETE", presign_url("DELETE", key, cfg=cfg), timeout=20)
        return True
    except Exception:  # noqa: BLE001
        return False


def download_to(key, out_path, progress_cb=None, cfg=None, timeout=300, chunk=256 * 1024):
    url = presign_url("GET", key, cfg=cfg)
    tmp = out_path + ".part"
    with urllib.request.urlopen(url, timeout=timeout) as resp:
        total = int(resp.headers.get("Content-Length") or 0)
        done = 0
        if progress_cb:
            progress_cb(0, total)
        with open(tmp, "wb") as f:
            while True:
                buf = resp.read(chunk)
                if not buf:
                    break
                f.write(buf)
                done += len(buf)
                if progress_cb:
                    try:
                        progress_cb(done, total)
                    except Exception:  # noqa: BLE001
                        pass
    if total and done != total:
        os.remove(tmp)
        raise RuntimeError(f"OSS 下载不完整：{done}/{total} 字节")
    os.replace(tmp, out_path)
    return out_path
