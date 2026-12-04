#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""HTTP 基础设施：路由装饰器、分发、JSON / 文件响应、前端单页应用兜底。

路由写法（见 studio/routes/*.py）：
    @get("/api/health")                         精确匹配，方法无参数（另有 @post / @patch / @delete）
    @get("/api/status/", prefix=True)           前缀匹配，方法接收 rest（前缀之后的部分）
同一路径先查精确路由，再按最长前缀匹配；GET 都没命中时尝试前端静态文件与单页应用路由。
"""
import functools
import json
import mimetypes
import os
import sys
from http.server import BaseHTTPRequestHandler
from studio.config import WEB_DIST_DIR

mimetypes.add_type("application/javascript", ".js")
mimetypes.add_type("text/css", ".css")
mimetypes.add_type("image/svg+xml", ".svg")

_SPA_EXCLUDED_PREFIXES = (
    "/api/", "/assets/", "/studio-assets/", "/results/", "/videos/", "/tts/", "/audio/", "/composed/",
)


def route(method, path, prefix=False):
    def deco(fn):
        fn.__dict__.setdefault("_routes", []).append((method, path, prefix))
        return fn
    return deco


get = functools.partial(route, "GET")
post = functools.partial(route, "POST")
delete = functools.partial(route, "DELETE")
patch = functools.partial(route, "PATCH")


class BaseHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def __init_subclass__(cls, **kw):
        super().__init_subclass__(**kw)
        exact, prefixes = {}, []
        for klass in reversed(cls.__mro__):
            for name, fn in vars(klass).items():
                for method, path, is_prefix in getattr(fn, "_routes", ()):
                    key = (method, path)
                    owner = next((n for m, p, n in prefixes if (m, p) == key), None) if is_prefix else exact.get(key)
                    if owner and owner != name:
                        raise RuntimeError(f"路由重复定义：{method} {path}（{owner} / {name}）")
                    if is_prefix:
                        prefixes.append((method, path, name))
                    else:
                        exact[key] = name
        cls._exact_routes = exact
        cls._prefix_routes = sorted(prefixes, key=lambda x: -len(x[1]))

    def _dispatch(self, method):
        path = self.path.split("?", 1)[0]
        name = self._exact_routes.get((method, path))
        if name:
            return getattr(self, name)()
        for m, prefix, name in self._prefix_routes:
            if m == method and path.startswith(prefix):
                return getattr(self, name)(path[len(prefix):])
        if method == "GET" and self._serve_frontend_fallback(path):
            return None
        self._json({"error": "没有这个地址"}, 404)
        return None

    def do_GET(self):  # noqa: N802
        self._dispatch("GET")

    def do_POST(self):  # noqa: N802
        self._dispatch("POST")

    def do_DELETE(self):  # noqa: N802
        self._dispatch("DELETE")

    def do_PATCH(self):  # noqa: N802
        self._dispatch("PATCH")

    def _serve_frontend_fallback(self, path):
        """前端构建产物（web/dist）里的静态文件；其余无扩展名路径交给单页应用路由。"""
        if self._serve_frontend_asset(path):
            return True
        if not path.startswith(_SPA_EXCLUDED_PREFIXES) and "." not in os.path.basename(path):
            self._serve_index()
            return True
        return False

    def _serve_index(self):
        """前端入口页（web/dist/index.html）。没有构建产物时明确提示，而不是返回一个空白页。"""
        dist_index = os.path.join(WEB_DIST_DIR, "index.html")
        if os.path.isfile(dist_index):
            self._file(dist_index, "text/html; charset=utf-8")
            return
        body = (
            "<!doctype html><meta charset='utf-8'><title>Comfy Studio</title>"
            "<p style='font-family:sans-serif;padding:2em'>前端还没有构建，请在项目根目录执行："
            "<code>npm --prefix frontend ci &amp;&amp; npm --prefix frontend run build</code></p>"
        ).encode("utf-8")
        self.send_response(503)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, fmt, *args):
        sys.stderr.write("%s - %s\n" % (self.address_string(), fmt % args))

    def _json(self, obj, code=200):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _read_json_body(self):
        length = int(self.headers.get("Content-Length") or 0)
        try:
            raw = self.rfile.read(length).decode("utf-8") if length else "{}"
            return json.loads(raw or "{}"), None
        except Exception:  # noqa: BLE001
            return None, "JSON 解析失败"

    def _file(self, path, ctype, support_range=False):
        try:
            file_size = os.path.getsize(path)
        except OSError:
            self._json({"error": "找不到文件"}, 404)
            return

        range_hdr = self.headers.get("Range") if support_range else None
        if range_hdr and range_hdr.startswith("bytes="):
            spec = range_hdr[len("bytes="):].split(",")[0].strip()
            parts = spec.split("-", 1)
            try:
                start = int(parts[0]) if parts[0] else 0
                end = int(parts[1]) if len(parts) > 1 and parts[1] else file_size - 1
            except ValueError:
                self.send_error(416)
                return
            end = min(end, file_size - 1)
            if start < 0 or start > end or start >= file_size:
                self.send_response(416)
                self.send_header("Content-Range", f"bytes */{file_size}")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            length = end - start + 1
            with open(path, "rb") as f:
                f.seek(start)
                chunk = f.read(length)
            self.send_response(206)
            self.send_header("Content-Type", ctype)
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Content-Range", f"bytes {start}-{end}/{file_size}")
            self.send_header("Content-Length", str(len(chunk)))
            self.end_headers()
            self.wfile.write(chunk)
            return

        with open(path, "rb") as f:
            body = f.read()
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        if support_range:
            self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _serve_frontend_asset(self, rel_path):
        dist_root = os.path.realpath(WEB_DIST_DIR)
        clean_rel = rel_path.lstrip("/")
        if not clean_rel:
            return False
        candidate = os.path.realpath(os.path.join(dist_root, clean_rel))
        if not candidate.startswith(dist_root + os.sep) or not os.path.isfile(candidate):
            return False
        ctype, _enc = mimetypes.guess_type(candidate)
        if candidate.endswith((".js", ".mjs")):
            ctype = "application/javascript; charset=utf-8"
        elif candidate.endswith(".css"):
            ctype = "text/css; charset=utf-8"
        self._file(candidate, ctype or "application/octet-stream")
        return True

    def _reject_body(self, msg, code=400):
        # 未读完的请求体会污染 keep-alive 连接，出错时直接关闭连接
        self.close_connection = True
        self._json({"error": msg}, code)
