#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""代码结构守护测试（不启动服务）。

    .venv/bin/python -m unittest tests.test_structure
"""
import ast
import glob
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

# 启动时会被重新赋值的模块变量：只能 config.X / state.X 访问，按名字 import 会拿到旧值
MUTABLE = {
    "studio.config": set(
        "COMFYUI WORKFLOW_PATH DB_PATH OUT_DIR VIDEO_DIR SUB_VIDEO_CACHE_DIR AUDIO_DIR TTS_DIR "
        "COMPOSED_DIR ASSETS_DIR ACTOR_DIR SFX_DIR STAGING_DIR".split()
    ),
    "studio.state": {"store", "gpu_mgr"},
}


def _py_files():
    files = [os.path.join(ROOT, "server.py")]
    files += glob.glob(os.path.join(ROOT, "studio", "**", "*.py"), recursive=True)
    files += glob.glob(os.path.join(ROOT, "tests", "*.py"))
    return files


class StructureTest(unittest.TestCase):
    def test_no_by_value_import_of_mutable_globals(self):
        bad = []
        for f in _py_files():
            tree = ast.parse(open(f, encoding="utf-8").read())
            for n in ast.walk(tree):
                if isinstance(n, ast.ImportFrom) and n.module in MUTABLE:
                    bad += [f"{os.path.relpath(f, ROOT)}: {a.name}" for a in n.names if a.name in MUTABLE[n.module]]
        self.assertEqual(bad, [], "请改成 config.X / state.X 属性访问")

    def test_core_does_not_depend_on_web_layer(self):
        bad = []
        for f in glob.glob(os.path.join(ROOT, "core", "*.py")):
            for n in ast.walk(ast.parse(open(f, encoding="utf-8").read())):
                mods = [n.module] if isinstance(n, ast.ImportFrom) else [a.name for a in getattr(n, "names", [])] \
                    if isinstance(n, ast.Import) else []
                bad += [f"{os.path.basename(f)}: {m}" for m in mods if m and (m == "server" or m.startswith("studio"))]
        self.assertEqual(bad, [])

    def test_routes_registered(self):
        from studio.handler import Handler
        exact = set(Handler._exact_routes)
        prefixes = {(m, p) for m, p, _n in Handler._prefix_routes}
        for key in [("GET", "/api/health"), ("POST", "/api/generate-video"), ("POST", "/api/agent/chat"),
                    ("GET", "/api/prompt-packs"), ("DELETE", "/api/agent/messages")]:
            self.assertIn(key, exact)
        self.assertIn(("GET", "/videos/"), prefixes)
        for _m, _p, name in Handler._prefix_routes:
            self.assertTrue(callable(getattr(Handler, name)))
        for name in Handler._exact_routes.values():
            self.assertTrue(callable(getattr(Handler, name)))


if __name__ == "__main__":
    unittest.main()
