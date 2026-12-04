#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""prompt_lib 加载器单测：合并语义、模板渲染与报错路径。

    .venv/bin/python -m unittest tests.test_prompt_lib
"""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from core import prompt_lib  # noqa: E402
from core.prompt_lib import PromptError, _merge, get_prompts, normalize_packs, render  # noqa: E402


class RenderTest(unittest.TestCase):
    def test_placeholders_and_dotted_lookup(self):
        self.assertEqual(render("a {{ x }} b {{ex.y}}", x=1, ex={"y": "Y"}), "a 1 b Y")

    def test_single_placeholder_line_removed_when_empty(self):
        self.assertEqual(render("one\n{{blank}}\ntwo\n", blank=""), "one\ntwo")

    def test_inline_empty_kept(self):
        self.assertEqual(render("x{{blank}}y", blank=""), "xy")

    def test_values_are_not_reparsed(self):
        self.assertEqual(render("{{v}}", v="{{nope}}"), "{{nope}}")

    def test_missing_var_raises(self):
        with self.assertRaises(PromptError):
            render("{{missing}}")


class MergeTest(unittest.TestCase):
    def test_id_list_replace_insert_append(self):
        base = {"r": [{"id": "a", "v": 1}, {"id": "c", "v": 3}]}
        pack = {"r": [{"id": "a", "v": 10}, {"id": "b", "v": 2, "insert_before": "c"}, {"id": "d", "v": 4}]}
        out = _merge(base, pack, "", strict=False)
        self.assertEqual([(x["id"], x["v"]) for x in out["r"]], [("a", 10), ("b", 2), ("c", 3), ("d", 4)])
        self.assertNotIn("insert_before", out["r"][1])

    def test_insert_before_unknown_id(self):
        with self.assertRaises(PromptError):
            _merge({"r": [{"id": "a"}]}, {"r": [{"id": "b", "insert_before": "zzz"}]}, "", strict=False)

    def test_base_files_may_not_redefine_keys(self):
        with self.assertRaises(PromptError):
            _merge({"t": {"k": "1"}}, {"t": {"k": "2"}}, "", strict=True)

    def test_tables_merge_recursively(self):
        out = _merge({"t": {"a": 1, "b": 2}}, {"t": {"b": 3}}, "", strict=False)
        self.assertEqual(out, {"t": {"a": 1, "b": 3}})


class PromptSetTest(unittest.TestCase):
    def test_unknown_pack(self):
        with self.assertRaises(PromptError):
            normalize_packs(["no_such_pack"])
        with self.assertRaises(PromptError):
            normalize_packs(["../etc"])

    def test_normalize_dedupes(self):
        self.assertEqual(normalize_packs(["hutong_jianbing", "", "hutong_jianbing"]), ("hutong_jianbing",))

    def test_available_packs_metadata(self):
        packs = {p["id"]: p for p in prompt_lib.available_packs()}
        self.assertIn("hutong_jianbing", packs)
        self.assertTrue(packs["hutong_jianbing"]["name"])

    def test_pack_isolation(self):
        base, legacy = get_prompts(), get_prompts(("hutong_jianbing",))
        self.assertIsNone(base.match_anchor("a street stall with a griddle"))
        self.assertEqual(legacy.match_anchor("a street stall with a griddle")["id"], "street_stall")
        self.assertEqual(base.match_anchor("at a wooden table")["id"], "fixed_table")
        _, base_no = base.iron_rules()
        _, legacy_no = legacy.iron_rules()
        self.assertEqual(base_no["anti_truncation"], 5)
        self.assertEqual(legacy_no["anti_truncation"], 6)
        self.assertNotIn("叮叮叔", base.iron_rules()[0])
        self.assertIn("叮叮叔", legacy.iron_rules()[0])

    def test_detect_medium(self):
        ps = get_prompts()
        self.assertEqual(ps.detect_medium(""), "live-action")
        self.assertEqual(ps.detect_medium("Cinematic live-action 35mm film look"), "live-action")
        self.assertEqual(ps.detect_medium("3D BJD porcelain doll style"), "stylized 3D-rendered")
        self.assertEqual(ps.detect_medium("japanese anime style"), "animated")
        self.assertEqual(ps.detect_medium("温暖水彩绘本"), "illustrated")

    def test_rewrite_conditions_and_warning(self):
        ps = get_prompts(("hutong_jianbing",))
        warnings = []
        out = ps.rewrite("llm_output", "a crepe on the griddle", scene="四合院", warnings=warnings)
        self.assertEqual(out, "a crispy golden Beijing jianbing on the plate")
        self.assertEqual(len(warnings), 1)
        self.assertEqual(ps.rewrite("llm_output", "a crepe", scene="胡同口煎饼摊"), "a crepe")
        self.assertEqual(ps.rewrite("llm_output", "crepe on a griddle", scene=""), "crepe on a griddle")
        self.assertEqual(get_prompts().rewrite("llm_output", "a crepe", scene="四合院"), "a crepe")

    def test_all_base_regexes_compile(self):
        # PromptSet 构造时会校验全部 rewrite / anchor 正则；这里确保每个规则包都能加载
        for p in prompt_lib.available_packs():
            get_prompts((p["id"],))



class StorageMigrationTest(unittest.TestCase):
    def test_existing_projects_get_legacy_packs(self):
        import sqlite3
        import tempfile
        from core.storage import LEGACY_RULE_PACKS, StudioStorage
        with tempfile.TemporaryDirectory() as tmp:
            db = os.path.join(tmp, "studio.db")
            st = StudioStorage(db)
            old = st.upsert_project({"title": "第1集"})
            st._conn.close()
            # 模拟规则包机制上线前的旧库：没有 rule_packs_json 列
            conn = sqlite3.connect(db)
            conn.execute("ALTER TABLE projects DROP COLUMN rule_packs_json")
            conn.commit()
            conn.close()
            st = StudioStorage(db)
            self.assertEqual(st.get_project(old["id"])["rule_packs"], list(LEGACY_RULE_PACKS))
            self.assertEqual(st.upsert_project({"title": "新项目"})["rule_packs"], [])
            # 不带 rule_packs 的保存保留原值；显式传入则覆盖
            self.assertEqual(st.upsert_project({"id": old["id"], "title": "改名"})["rule_packs"], list(LEGACY_RULE_PACKS))
            self.assertEqual(st.upsert_project({"id": old["id"], "rule_packs": []})["rule_packs"], [])
            st._conn.close()


if __name__ == "__main__":
    unittest.main()
