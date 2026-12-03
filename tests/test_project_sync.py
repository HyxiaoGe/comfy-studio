#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""项目局部更新：diff_project / apply_project_changes 语义，以及并发写入不互相覆盖。

    .venv/bin/python -m unittest tests.test_project_sync
"""
import copy
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from core.storage import StudioStorage, diff_project  # noqa: E402


def _shot(uid, **kw):
    base = {"uid": uid, "prompt": f"p-{uid}", "sceneZh": "", "duration": 5, "videoFilename": "", "videoStatus": "idle"}
    base.update(kw)
    return base


class _StoreCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.st = StudioStorage(os.path.join(self._tmp.name, "studio.db"))
        self.proj = self.st.upsert_project({
            "title": "第1集", "prefix": "35mm", "shots": [_shot("a"), _shot("b"), _shot("c")],
        })
        self.pid = self.proj["id"]

    def tearDown(self):
        self.st._conn.close()
        self._tmp.cleanup()

    def uids(self, proj=None):
        return [s["uid"] for s in (proj or self.st.get_project(self.pid))["shots"]]


class DiffTest(unittest.TestCase):
    def test_no_change(self):
        p = {"title": "x", "shots": [_shot("a")]}
        self.assertIsNone(diff_project(p, copy.deepcopy(p)))

    def test_field_level_shot_diff(self):
        before = {"title": "x", "shots": [_shot("a"), _shot("b")]}
        after = copy.deepcopy(before)
        after["shots"][1]["sceneZh"] = "新画面"
        after["title"] = "y"
        self.assertEqual(diff_project(before, after), {
            "fields": {"title": "y"},
            "shots": {"upsert": [{"uid": "b", "sceneZh": "新画面"}]},
        })

    def test_add_delete_reorder(self):
        before = {"shots": [_shot("a"), _shot("b"), _shot("c")]}
        appended = {"shots": [_shot("a"), _shot("c"), _shot("d")]}
        d = diff_project(before, appended)
        self.assertEqual(d["shots"]["delete"], ["b"])
        self.assertEqual(d["shots"]["upsert"], [_shot("d")])
        self.assertNotIn("order", d["shots"])  # 删除 + 末尾追加不需要 order
        inserted = {"shots": [_shot("a"), _shot("d"), _shot("b"), _shot("c")]}
        self.assertEqual(diff_project(before, inserted)["shots"]["order"], ["a", "d", "b", "c"])
        swapped = {"shots": [_shot("b"), _shot("a"), _shot("c")]}
        self.assertEqual(diff_project(before, swapped)["shots"]["order"], ["b", "a", "c"])

    def test_removed_key_becomes_none(self):
        before = {"shots": [_shot("a", sfxMix={"sfxName": "铃"})]}
        after = {"shots": [_shot("a")]}
        self.assertEqual(diff_project(before, after)["shots"]["upsert"], [{"uid": "a", "sfxMix": None}])


class ApplyTest(_StoreCase):
    def test_only_listed_fields_written(self):
        out = self.st.apply_project_changes(self.pid, {
            "fields": {"title": "第1集·改"},
            "shots": {"upsert": [{"uid": "b", "sceneZh": "四合院"}]},
        })
        self.assertEqual(out["title"], "第1集·改")
        self.assertEqual(out["prefix"], "35mm")
        b = out["shots"][1]
        self.assertEqual((b["sceneZh"], b["prompt"]), ("四合院", "p-b"))

    def test_add_delete_order_and_unknown(self):
        out = self.st.apply_project_changes(self.pid, {"shots": {
            "upsert": [_shot("d")], "delete": ["a"], "order": ["d", "c", "b"],
        }})
        self.assertEqual(self.uids(out), ["d", "c", "b"])
        # order 里没列出的分镜（例如 Agent 刚新增的）保留并排在最后
        self.st.apply_project_changes(self.pid, {"shots": {"upsert": [_shot("e")]}})
        out = self.st.apply_project_changes(self.pid, {"shots": {"order": ["b", "c", "d"]}})
        self.assertEqual(self.uids(out), ["b", "c", "d", "e"])
        # 删除后又出现在 upsert 里的 uid 不会被复活
        out = self.st.apply_project_changes(self.pid, {"shots": {"delete": ["e"], "upsert": [{"uid": "e", "prompt": "x"}]}})
        self.assertNotIn("e", self.uids(out))
        with self.assertRaises(ValueError):
            self.st.apply_project_changes(self.pid, {"fields": {"shots": []}})
        self.assertIsNone(self.st.apply_project_changes("proj_none", {"fields": {"title": "x"}}))

    def test_fields_are_normalized(self):
        out = self.st.apply_project_changes(self.pid, {"fields": {"title": "  ", "dialogue_mode": "bogus", "seed": True}})
        self.assertEqual((out["title"], out["dialogue_mode"], out["seed"]), ("未命名分镜项目", "narration", 42))

    def test_stale_client_does_not_clobber_worker_result(self):
        """复现修复前的问题：浏览器拿着旧项目编辑第 1 镜，同时后台任务回写了第 2 镜的视频。"""
        client_view = self.st.get_project(self.pid)
        self.st.patch_project_shot(self.pid, "b", {"videoFilename": "job_v02.mp4", "videoStatus": "ready"})
        edited = copy.deepcopy(client_view)
        edited["shots"][0]["sceneZh"] = "老白抬头"
        self.st.apply_project_changes(self.pid, diff_project(client_view, edited))
        cur = self.st.get_project(self.pid)
        self.assertEqual(cur["shots"][0]["sceneZh"], "老白抬头")
        self.assertEqual(cur["shots"][1]["videoFilename"], "job_v02.mp4")
        # 对照：旧的整份覆盖会把视频冲掉
        self.st.upsert_project(edited)
        self.assertEqual(self.st.get_project(self.pid)["shots"][1]["videoFilename"], "")


class AgentContextTest(_StoreCase):
    def test_agent_save_keeps_concurrent_writes(self):
        from studio import config, state
        from studio.agent import AgentContext
        old = (state.store, config.DB_PATH)
        state.store, config.DB_PATH = self.st, self.st.db_path  # get_store() 按 DB_PATH 校验单例
        try:
            ctx = AgentContext()
            proj = ctx.get_project(self.pid)
            # Agent 等大模型编译期间：后台任务回写第 3 镜视频，前端改了标题
            self.st.patch_project_shot(self.pid, "c", {"videoFilename": "job_v03.mp4"})
            self.st.apply_project_changes(self.pid, {"fields": {"title": "用户改的标题"}})
            proj["shots"][0]["duration"] = 7
            proj["shots"].append(_shot("z"))
            saved = ctx.save_project(proj)
            self.assertEqual(saved["shots"][0]["duration"], 7)
            self.assertEqual(saved["shots"][2]["videoFilename"], "job_v03.mp4")
            self.assertEqual(saved["title"], "用户改的标题")
            self.assertEqual(self.uids(saved), ["a", "b", "c", "z"])
            # 同一个 ctx 第二次保存以上次保存结果为基准
            saved["shots"][1]["prompt"] = "第二次"
            self.assertEqual(ctx.save_project(saved)["shots"][1]["prompt"], "第二次")
        finally:
            state.store, config.DB_PATH = old


if __name__ == "__main__":
    unittest.main()
