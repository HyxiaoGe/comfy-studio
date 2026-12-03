#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Comfy Studio 轻量级存储层（基于 Python 标准库 sqlite3）
负责项目草稿、分镜生成任务与 FFmpeg 合成成片记录的持久化。
"""

import json
import os
import sqlite3
import threading
import time
import uuid


def _json_dumps(obj):
    return json.dumps(obj, ensure_ascii=False)


def _json_loads(raw, default):
    if not raw:
        return default
    try:
        return json.loads(raw)
    except Exception:  # noqa: BLE001
        return default


# 演员档案扩展字段（题材 / 角色定位 / 外貌与音色描述 / 百炼音色 ID / 来源模板）
ACTOR_PROFILE_FIELDS = (
    "genre", "role_type", "gender", "age_group", "appearance", "voice_prompt", "voice_id", "template_id",
    "art_style", "image_source", "signature_sfx_id",
)


# 规则包机制上线前创建的项目所使用的规则包
LEGACY_RULE_PACKS = ("hutong_jianbing",)


def _clean_rule_packs(val):
    if not isinstance(val, list):
        return None
    out = []
    for p in val:
        p = str(p or "").strip()
        if p and p not in out:
            out.append(p)
    return out


# 项目级字段 → 数据库列；shots 单独处理
PROJECT_FIELD_COLUMNS = {
    "title": "title",
    "mode": "mode",
    "dialogue_mode": "dialogue_mode",
    "prefix": "prefix",
    "negative_prompt": "negative_prompt",
    "seed": "seed",
    "width": "width",
    "height": "height",
    "ref_images": "refs_json",
    "rule_packs": "rule_packs_json",
}
_JSON_FIELDS = {"ref_images", "rule_packs"}


def _int_or(val, default):
    return val if isinstance(val, int) and not isinstance(val, bool) else default


def normalize_project_field(key, val):
    """单个项目级字段的规范化（新建与局部更新共用同一套规则）。"""
    if key == "title":
        return (val or "").strip() if isinstance(val, str) and val.strip() else "未命名分镜项目"
    if key == "mode":
        return (val or "").strip() if isinstance(val, str) and val.strip() else "storyboard"
    if key == "dialogue_mode":
        raw = val.strip() if isinstance(val, str) else ""
        return raw if raw in ("narration", "dialogue_en", "dialogue_zh") else "narration"
    if key in ("prefix", "negative_prompt"):
        return val if isinstance(val, str) else ""
    if key == "seed":
        return _int_or(val, 42)
    if key == "width":
        return _int_or(val, 1344)
    if key == "height":
        return _int_or(val, 768)
    if key == "ref_images":
        return val if isinstance(val, list) else []
    if key == "rule_packs":
        return _clean_rule_packs(val) or []
    raise KeyError(key)


def diff_project(before, after):
    """比较同一项目的两个版本，返回 apply_project_changes 可用的改动；没有改动时返回 None。

    分镜按 uid 对齐，只记录值发生变化的字段；after 里缺失的字段视为置空（None）。
    """
    fields = {k: after[k] for k in PROJECT_FIELD_COLUMNS if k in after and after.get(k) != before.get(k)}
    b_shots = {s.get("uid"): s for s in before.get("shots") or [] if isinstance(s, dict)}
    a_list = [s for s in after.get("shots") or [] if isinstance(s, dict) and s.get("uid")]
    upsert = []
    for s in a_list:
        old = b_shots.get(s["uid"])
        if old is None:
            upsert.append(dict(s))
            continue
        changed = {k: s.get(k) for k in set(s) | set(old) if k != "uid" and s.get(k) != old.get(k)}
        if changed:
            upsert.append({"uid": s["uid"], **changed})
    a_uids = [s["uid"] for s in a_list]
    a_set = set(a_uids)
    delete = [u for u in b_shots if u not in a_set]
    # 服务端默认结果：保留的旧分镜按原顺序，新分镜追加到末尾；只有实际顺序与之不同时才需要 order
    default_order = [u for u in b_shots if u in a_set] + [u for u in a_uids if u not in b_shots]
    order = a_uids if a_uids != default_order else None
    shots = {}
    if upsert:
        shots["upsert"] = upsert
    if delete:
        shots["delete"] = delete
    if order is not None:
        shots["order"] = order
    if not fields and not shots:
        return None
    return {"fields": fields, "shots": shots}


class StudioStorage:
    """线程安全的单文件 SQLite 存储层（WAL 模式）。"""

    def __init__(self, db_path):
        self.db_path = os.path.abspath(db_path)
        os.makedirs(os.path.dirname(self.db_path), exist_ok=True)
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(self.db_path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        with self._lock:
            self._conn.execute("PRAGMA journal_mode=WAL;")
            self._conn.execute("PRAGMA synchronous=NORMAL;")
            self._init_schema()

    def _init_schema(self):
        self._conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS projects (
                id TEXT PRIMARY KEY,
                title TEXT NOT NULL,
                mode TEXT NOT NULL DEFAULT 'storyboard',
                prefix TEXT NOT NULL DEFAULT '',
                negative_prompt TEXT NOT NULL DEFAULT '',
                seed INTEGER NOT NULL DEFAULT 42,
                width INTEGER NOT NULL DEFAULT 1344,
                height INTEGER NOT NULL DEFAULT 768,
                shots_json TEXT NOT NULL DEFAULT '[]',
                created_at REAL NOT NULL,
                updated_at REAL NOT NULL
            );

            CREATE TABLE IF NOT EXISTS jobs (
                id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL DEFAULT '',
                mode TEXT NOT NULL DEFAULT 'image',
                status TEXT NOT NULL,
                done INTEGER NOT NULL DEFAULT 0,
                total INTEGER NOT NULL DEFAULT 0,
                current_index INTEGER NOT NULL DEFAULT 0,
                width INTEGER NOT NULL DEFAULT 1344,
                height INTEGER NOT NULL DEFAULT 768,
                seed INTEGER NOT NULL DEFAULT 42,
                negative_prompt TEXT NOT NULL DEFAULT '',
                prompts_json TEXT NOT NULL DEFAULT '[]',
                results_json TEXT NOT NULL DEFAULT '[]',
                items_json TEXT NOT NULL DEFAULT '[]',
                error TEXT NOT NULL DEFAULT '',
                created_at REAL NOT NULL,
                updated_at REAL NOT NULL
            );

            CREATE TABLE IF NOT EXISTS compositions (
                id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL,
                done INTEGER NOT NULL DEFAULT 0,
                total INTEGER NOT NULL DEFAULT 0,
                stage TEXT NOT NULL DEFAULT '',
                filename TEXT NOT NULL DEFAULT '',
                encoder TEXT NOT NULL DEFAULT '',
                width INTEGER NOT NULL DEFAULT 1344,
                height INTEGER NOT NULL DEFAULT 768,
                fps INTEGER NOT NULL DEFAULT 30,
                duration REAL NOT NULL DEFAULT 0.0,
                shots_json TEXT NOT NULL DEFAULT '[]',
                error TEXT NOT NULL DEFAULT '',
                created_at REAL NOT NULL,
                updated_at REAL NOT NULL
            );

            CREATE TABLE IF NOT EXISTS actors (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                persona TEXT NOT NULL DEFAULT '',
                image_filename TEXT NOT NULL DEFAULT '',
                audio_filename TEXT NOT NULL DEFAULT '',
                audio_duration REAL NOT NULL DEFAULT 0.0,
                tags_json TEXT NOT NULL DEFAULT '[]',
                created_at REAL NOT NULL,
                updated_at REAL NOT NULL
            );

            CREATE TABLE IF NOT EXISTS sfx_assets (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                category TEXT NOT NULL DEFAULT 'prop',
                description TEXT NOT NULL DEFAULT '',
                filename TEXT NOT NULL,
                duration REAL NOT NULL DEFAULT 0.0,
                default_volume REAL NOT NULL DEFAULT 1.35,
                created_at REAL NOT NULL
            );

            CREATE TABLE IF NOT EXISTS studio_settings (
                key TEXT PRIMARY KEY,
                value TEXT,
                updated_at REAL
            );

            CREATE TABLE IF NOT EXISTS agent_messages (
                id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL,
                role TEXT NOT NULL,
                content TEXT NOT NULL DEFAULT '',
                meta_json TEXT NOT NULL DEFAULT '{}',
                created_at REAL NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_agent_messages_proj ON agent_messages(project_id, created_at);

            CREATE INDEX IF NOT EXISTS idx_projects_updated ON projects(updated_at DESC);
            CREATE INDEX IF NOT EXISTS idx_jobs_created ON jobs(created_at DESC);
            CREATE INDEX IF NOT EXISTS idx_comp_created ON compositions(created_at DESC);
            """
        )
        cols = {
            row["name"]
            for row in self._conn.execute("PRAGMA table_info(jobs)").fetchall()
        }
        if "shot_uids_json" not in cols:
            self._conn.execute(
                "ALTER TABLE jobs ADD COLUMN shot_uids_json TEXT NOT NULL DEFAULT '[]'"
            )
        if "failed_json" not in cols:
            # 单镜失败记录：[{index, uid, error}]（一镜失败不再连累整批）
            self._conn.execute(
                "ALTER TABLE jobs ADD COLUMN failed_json TEXT NOT NULL DEFAULT '[]'"
            )
        pcols = {
            row["name"]
            for row in self._conn.execute("PRAGMA table_info(projects)").fetchall()
        }
        if "refs_json" not in pcols:
            self._conn.execute(
                "ALTER TABLE projects ADD COLUMN refs_json TEXT NOT NULL DEFAULT '[]'"
            )
        acols = {
            row["name"]
            for row in self._conn.execute("PRAGMA table_info(actors)").fetchall()
        }
        for col in ACTOR_PROFILE_FIELDS:
            if col not in acols:
                self._conn.execute(f"ALTER TABLE actors ADD COLUMN {col} TEXT NOT NULL DEFAULT ''")
        if "dialogue_mode" not in pcols:
            self._conn.execute(
                "ALTER TABLE projects ADD COLUMN dialogue_mode TEXT NOT NULL DEFAULT 'narration'"
            )
        if "rule_packs_json" not in pcols:
            # 提示词规则包（prompts/packs/*.toml）。新项目默认不启用任何规则包；
            # 上线前已存在的项目都是在旧的全局规则下创建的，自动启用 LEGACY_RULE_PACKS 保证提示词不变。
            self._conn.execute(
                "ALTER TABLE projects ADD COLUMN rule_packs_json TEXT NOT NULL DEFAULT '[]'"
            )
            self._conn.execute(
                "UPDATE projects SET rule_packs_json = ?", (_json_dumps(list(LEGACY_RULE_PACKS)),)
            )
        self._conn.commit()

    def close(self):
        with self._lock:
            self._conn.close()

    def mark_interrupted_on_startup(self):
        """服务重启后，将遗留的 queued/running 任务标记为 interrupted。"""
        now = time.time()
        with self._lock:
            self._conn.execute(
                """
                UPDATE jobs
                SET status = 'interrupted',
                    error = CASE WHEN error = '' THEN '服务重启，任务已中断' ELSE error END,
                    updated_at = ?
                WHERE status IN ('queued', 'running')
                """,
                (now,),
            )
            self._conn.execute(
                """
                UPDATE compositions
                SET status = 'interrupted',
                    stage = '服务重启，合成已中断',
                    error = CASE WHEN error = '' THEN '服务重启，合成已中断' ELSE error END,
                    updated_at = ?
                WHERE status IN ('queued', 'running')
                """,
                (now,),
            )
            self._conn.commit()

    # -------------------- Projects --------------------

    @staticmethod
    def _row_to_project(row):
        if row is None:
            return None
        shots = _json_loads(row["shots_json"], [])
        if not isinstance(shots, list):
            shots = []
        keys = row.keys()
        ref_images = _json_loads(row["refs_json"], []) if "refs_json" in keys else []
        if not isinstance(ref_images, list):
            ref_images = []
        dialogue_mode = (row["dialogue_mode"] if "dialogue_mode" in keys else "") or "narration"
        rule_packs = _clean_rule_packs(_json_loads(row["rule_packs_json"], [])) if "rule_packs_json" in keys else []
        return {
            "id": row["id"],
            "title": row["title"],
            "mode": row["mode"],
            "dialogue_mode": dialogue_mode,
            "prefix": row["prefix"],
            "negative_prompt": row["negative_prompt"],
            "seed": row["seed"],
            "width": row["width"],
            "height": row["height"],
            "shots": shots,
            "ref_images": ref_images,
            "rule_packs": rule_packs or [],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    def upsert_project(self, data):
        now = time.time()
        pid = (data.get("id") or "").strip() or f"proj_{uuid.uuid4().hex[:10]}"
        title = normalize_project_field("title", data.get("title"))
        mode = normalize_project_field("mode", data.get("mode"))
        dialogue_mode = normalize_project_field("dialogue_mode", data.get("dialogue_mode"))
        prefix = normalize_project_field("prefix", data.get("prefix"))
        negative = normalize_project_field("negative_prompt", data.get("negative_prompt"))
        seed = normalize_project_field("seed", data.get("seed"))
        width = normalize_project_field("width", data.get("width"))
        height = normalize_project_field("height", data.get("height"))
        shots = data.get("shots") if isinstance(data.get("shots"), list) else []
        ref_images = normalize_project_field("ref_images", data.get("ref_images"))
        rule_packs = _clean_rule_packs(data.get("rule_packs"))

        with self._lock:
            existing = self._conn.execute(
                "SELECT created_at, rule_packs_json FROM projects WHERE id = ?", (pid,)
            ).fetchone()
            created_at = existing["created_at"] if existing else now
            if rule_packs is None:
                # 请求里没带 rule_packs（例如前端自动保存）时保留原值
                rule_packs = _clean_rule_packs(_json_loads(existing["rule_packs_json"], [])) if existing else []
            self._conn.execute(
                """
                INSERT INTO projects (
                    id, title, mode, dialogue_mode, prefix, negative_prompt, seed,
                    width, height, shots_json, refs_json, rule_packs_json, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    title = excluded.title,
                    mode = excluded.mode,
                    dialogue_mode = excluded.dialogue_mode,
                    prefix = excluded.prefix,
                    negative_prompt = excluded.negative_prompt,
                    seed = excluded.seed,
                    width = excluded.width,
                    height = excluded.height,
                    shots_json = excluded.shots_json,
                    refs_json = excluded.refs_json,
                    rule_packs_json = excluded.rule_packs_json,
                    updated_at = excluded.updated_at
                """,
                (
                    pid, title, mode, dialogue_mode, prefix, negative, seed,
                    width, height, _json_dumps(shots), _json_dumps(ref_images), _json_dumps(rule_packs or []),
                    created_at, now,
                ),
            )
            self._conn.commit()
            row = self._conn.execute("SELECT * FROM projects WHERE id = ?", (pid,)).fetchone()
        return self._row_to_project(row)

    def get_project(self, pid):
        with self._lock:
            row = self._conn.execute("SELECT * FROM projects WHERE id = ?", (pid,)).fetchone()
        return self._row_to_project(row)

    def get_latest_project(self):
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM projects ORDER BY updated_at DESC LIMIT 1"
            ).fetchone()
        return self._row_to_project(row)

    def list_projects(self, limit=50, image_dir=None, video_dir=None):
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM projects ORDER BY updated_at DESC LIMIT ?", (int(limit),)
            ).fetchall()
        out = []
        for row in rows:
            shots = _json_loads(row["shots_json"], [])
            img_files = []
            vid_files = []
            ready_count = 0
            for s in shots:
                if not isinstance(s, dict):
                    continue
                fn = (s.get("filename") or "").strip()
                vfn = (s.get("videoFilename") or "").strip()
                has_img = bool(fn and (not image_dir or os.path.isfile(os.path.join(image_dir, fn))))
                has_vid = bool(vfn and (not video_dir or os.path.isfile(os.path.join(video_dir, vfn))))
                if has_img:
                    img_files.append(fn)
                if has_vid:
                    vid_files.append(vfn)
                if has_img or has_vid:
                    ready_count += 1
            out.append({
                "id": row["id"],
                "title": row["title"],
                "mode": row["mode"],
                "width": row["width"],
                "height": row["height"],
                "seed": row["seed"],
                "shot_count": len(shots),
                "ready_count": ready_count,
                "video_count": len(vid_files),
                "cover_filename": img_files[0] if img_files else "",
                "cover_video": vid_files[0] if vid_files else "",
                "created_at": row["created_at"],
                "updated_at": row["updated_at"],
            })
        return out

    def delete_project(self, pid):
        with self._lock:
            cur = self._conn.execute("DELETE FROM projects WHERE id = ?", (pid,))
            self._conn.commit()
            return cur.rowcount > 0

    def apply_project_changes(self, pid, changes):
        """在一把锁内原子地应用局部改动，返回更新后的项目；项目不存在时返回 None。

        changes = {
            "fields": {"title": ..., "ref_images": [...], ...},        # 只写出现的项目级字段
            "shots": {
                "upsert": [{"uid": "...", "<field>": value, ...}],     # 已有分镜只改出现的字段，新 uid 追加到末尾
                "delete": ["uid", ...],
                "order": ["uid", ...],                                  # 可选；未列出的分镜（如别处刚新增的）排在最后
            },
        }
        与整份覆盖的 upsert_project 不同，这里不会碰没有出现在 changes 里的字段，
        因此前端、导演 Agent 与后台任务可以同时写同一个项目而不互相覆盖。
        """
        fields = (changes or {}).get("fields") or {}
        shot_ops = (changes or {}).get("shots") or {}
        unknown = set(fields) - set(PROJECT_FIELD_COLUMNS)
        if unknown:
            raise ValueError(f"不支持修改的项目字段：{'、'.join(sorted(unknown))}")
        now = time.time()
        with self._lock:
            row = self._conn.execute("SELECT * FROM projects WHERE id = ?", (pid,)).fetchone()
            if row is None:
                return None
            sets, params = [], []
            for key, val in fields.items():
                norm = normalize_project_field(key, val)
                sets.append(f"{PROJECT_FIELD_COLUMNS[key]} = ?")
                params.append(_json_dumps(norm) if key in _JSON_FIELDS else norm)
            if shot_ops:
                shots = [x for x in _json_loads(row["shots_json"], []) if isinstance(x, dict)]
                by_uid = {x.get("uid"): x for x in shots}
                deleted = {u for u in shot_ops.get("delete") or [] if isinstance(u, str)}
                for item in shot_ops.get("upsert") or []:
                    uid = item.get("uid") if isinstance(item, dict) else None
                    if not isinstance(uid, str) or not uid or uid in deleted:
                        continue
                    if uid in by_uid:
                        by_uid[uid].update({k: v for k, v in item.items() if k != "uid"})
                    else:
                        new_shot = dict(item)
                        shots.append(new_shot)
                        by_uid[uid] = new_shot
                shots = [x for x in shots if x.get("uid") not in deleted]
                order = shot_ops.get("order")
                if isinstance(order, list):
                    pos = {u: i for i, u in enumerate(order) if isinstance(u, str)}
                    shots.sort(key=lambda x: pos.get(x.get("uid"), len(pos)))  # sort 稳定：未列出的保持原相对顺序
                sets.append("shots_json = ?")
                params.append(_json_dumps(shots))
            if sets:
                sets.append("updated_at = ?")
                params.append(now)
                self._conn.execute(f"UPDATE projects SET {', '.join(sets)} WHERE id = ?", (*params, pid))
                self._conn.commit()
                row = self._conn.execute("SELECT * FROM projects WHERE id = ?", (pid,)).fetchone()
        return self._row_to_project(row)

    def patch_project_shot(self, pid, shot_uid, fields):
        """在服务端线程安全地回写单个分镜的生成产物，避免浏览器刷新或后台断开导致进度丢失。"""
        if not pid or not shot_uid or not isinstance(fields, dict):
            return False
        now = time.time()
        with self._lock:
            row = self._conn.execute(
                "SELECT shots_json FROM projects WHERE id = ?", (pid,)
            ).fetchone()
            if row is None:
                return False
            shots = _json_loads(row["shots_json"], [])
            if not isinstance(shots, list):
                return False
            updated = False
            for idx, s in enumerate(shots):
                if isinstance(s, dict) and s.get("uid") == shot_uid:
                    next_s = dict(s)
                    if fields.get("filename") and fields.get("filename") != s.get("filename"):
                        next_s["imgVer"] = int(s.get("imgVer") or 0) + 1
                    if fields.get("videoFilename") and fields.get("videoFilename") != s.get("videoFilename"):
                        next_s["videoVer"] = int(s.get("videoVer") or 0) + 1
                    next_s.update(fields)
                    shots[idx] = next_s
                    updated = True
                    break
            if not updated:
                return False
            self._conn.execute(
                "UPDATE projects SET shots_json = ?, updated_at = ? WHERE id = ?",
                (_json_dumps(shots), now, pid),
            )
            self._conn.commit()
            return True

    # -------------------- Jobs --------------------

    @staticmethod
    def _row_to_job(row):
        if row is None:
            return None
        keys = row.keys()
        return {
            "id": row["id"],
            "project_id": row["project_id"],
            "mode": row["mode"],
            "status": row["status"],
            "done": row["done"],
            "total": row["total"],
            "current_index": row["current_index"],
            "width": row["width"],
            "height": row["height"],
            "seed": row["seed"],
            "negative_prompt": row["negative_prompt"],
            "prompts": _json_loads(row["prompts_json"], []),
            "shot_uids": _json_loads(row["shot_uids_json"], []) if "shot_uids_json" in keys else [],
            "results": _json_loads(row["results_json"], []),
            "items": _json_loads(row["items_json"], []),
            "failed": _json_loads(row["failed_json"], []) if "failed_json" in keys else [],
            "error": row["error"],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    def create_job(self, job):
        now = time.time()
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO jobs (
                    id, project_id, mode, status, done, total, current_index,
                    width, height, seed, negative_prompt, prompts_json,
                    shot_uids_json, results_json, items_json, error, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    job["id"],
                    job.get("project_id") or "",
                    job.get("mode") or "image",
                    job["status"],
                    job.get("done", 0),
                    job.get("total", 0),
                    job.get("current_index", 0),
                    job.get("width", 1344),
                    job.get("height", 768),
                    job.get("seed", 42),
                    job.get("negative_prompt") or "",
                    _json_dumps(job.get("prompts") or []),
                    _json_dumps(job.get("shot_uids") or []),
                    _json_dumps(job.get("results") or []),
                    _json_dumps(job.get("items") or []),
                    job.get("error") or "",
                    now,
                    now,
                ),
            )
            self._conn.commit()

    def update_job(self, job_id, **fields):
        mapping = {
            "status": "status",
            "done": "done",
            "total": "total",
            "current_index": "current_index",
            "error": "error",
            "results": ("results_json", _json_dumps),
            "items": ("items_json", _json_dumps),
            "failed": ("failed_json", _json_dumps),
        }
        sets = ["updated_at = ?"]
        params = [time.time()]
        for key, val in fields.items():
            if key not in mapping:
                continue
            spec = mapping[key]
            if isinstance(spec, tuple):
                col, conv = spec
                sets.append(f"{col} = ?")
                params.append(conv(val))
            else:
                sets.append(f"{spec} = ?")
                params.append(val)
        params.append(job_id)
        with self._lock:
            self._conn.execute(
                f"UPDATE jobs SET {', '.join(sets)} WHERE id = ?",
                params,
            )
            self._conn.commit()

    def get_job(self, job_id):
        with self._lock:
            row = self._conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
        return self._row_to_job(row)

    def list_jobs(self, limit=30):
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM jobs ORDER BY created_at DESC LIMIT ?", (int(limit),)
            ).fetchall()
        return [self._row_to_job(r) for r in rows]

    # -------------------- Compositions --------------------

    @staticmethod
    def _row_to_composition(row):
        if row is None:
            return None
        fname = row["filename"] or ""
        keys = row.keys()
        proj_title = row["project_title"] if "project_title" in keys and row["project_title"] else ""
        return {
            "id": row["id"],
            "project_id": row["project_id"],
            "project_title": proj_title,
            "status": row["status"],
            "done": row["done"],
            "total": row["total"],
            "stage": row["stage"],
            "filename": fname,
            "video_url": f"/composed/{fname}" if fname else "",
            "encoder": row["encoder"],
            "width": row["width"],
            "height": row["height"],
            "fps": row["fps"],
            "duration": row["duration"],
            "shots": _json_loads(row["shots_json"], []),
            "error": row["error"],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    def create_composition(self, cjob):
        now = time.time()
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO compositions (
                    id, project_id, status, done, total, stage, filename,
                    encoder, width, height, fps, duration, shots_json, error,
                    created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    cjob["id"],
                    cjob.get("project_id") or "",
                    cjob["status"],
                    cjob.get("done", 0),
                    cjob.get("total", 0),
                    cjob.get("stage") or "",
                    cjob.get("filename") or "",
                    cjob.get("encoder") or "",
                    cjob.get("width", 1344),
                    cjob.get("height", 768),
                    cjob.get("fps", 30),
                    cjob.get("duration", 0.0),
                    _json_dumps(cjob.get("shots_meta") or []),
                    cjob.get("error") or "",
                    now,
                    now,
                ),
            )
            self._conn.commit()

    def update_composition(self, cid, **fields):
        allowed = {"status", "done", "total", "stage", "filename", "encoder", "duration", "error"}
        sets = ["updated_at = ?"]
        params = [time.time()]
        for key, val in fields.items():
            if key in allowed:
                sets.append(f"{key} = ?")
                params.append(val)
        params.append(cid)
        with self._lock:
            self._conn.execute(
                f"UPDATE compositions SET {', '.join(sets)} WHERE id = ?",
                params,
            )
            self._conn.commit()

    def get_composition(self, cid):
        with self._lock:
            row = self._conn.execute(
                """
                SELECT c.*, COALESCE(p.title, '') AS project_title
                FROM compositions c
                LEFT JOIN projects p ON c.project_id = p.id
                WHERE c.id = ?
                """,
                (cid,),
            ).fetchone()
        return self._row_to_composition(row)

    def list_compositions(self, limit=40, composed_dir=None):
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT c.*, COALESCE(p.title, '') AS project_title
                FROM compositions c
                LEFT JOIN projects p ON c.project_id = p.id
                ORDER BY c.created_at DESC
                LIMIT ?
                """,
                (int(limit),),
            ).fetchall()
        out = []
        for row in rows:
            item = self._row_to_composition(row)
            if composed_dir and item["filename"]:
                item["file_exists"] = os.path.exists(os.path.join(composed_dir, item["filename"]))
            else:
                item["file_exists"] = bool(item["filename"])
            out.append(item)
        return out

    def delete_composition(self, cid, composed_dir=None):
        with self._lock:
            row = self._conn.execute(
                "SELECT filename FROM compositions WHERE id = ?", (cid,)
            ).fetchone()
            if row is None:
                return False
            fname = row["filename"]
            self._conn.execute("DELETE FROM compositions WHERE id = ?", (cid,))
            self._conn.commit()
        if composed_dir and fname:
            fpath = os.path.join(composed_dir, fname)
            if os.path.exists(fpath):
                os.remove(fpath)
        return True

    # -------------------- Actors (剧组演员库) --------------------

    @staticmethod
    def _row_to_actor(row):
        if row is None:
            return None
        tags = _json_loads(row["tags_json"], [])
        return {
            "id": row["id"],
            "name": row["name"],
            "persona": row["persona"] or "",
            "image_filename": row["image_filename"] or "",
            "audio_filename": row["audio_filename"] or "",
            "audio_duration": float(row["audio_duration"] or 0.0),
            "tags": tags if isinstance(tags, list) else [],
            **{k: (row[k] if k in row.keys() else "") or "" for k in ACTOR_PROFILE_FIELDS},
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    def list_actors(self):
        with self._lock:
            rows = self._conn.execute("SELECT * FROM actors ORDER BY created_at ASC").fetchall()
        return [self._row_to_actor(r) for r in rows]

    def get_actor(self, actor_id):
        with self._lock:
            row = self._conn.execute("SELECT * FROM actors WHERE id = ?", (actor_id,)).fetchone()
        return self._row_to_actor(row)

    def count_actors(self):
        with self._lock:
            return int(self._conn.execute("SELECT COUNT(*) FROM actors").fetchone()[0])

    def upsert_actor(self, data):
        now = time.time()
        aid = (str(data.get("id") or "")).strip() or f"actor_{uuid.uuid4().hex[:10]}"
        name = (str(data.get("name") or "")).strip() or "未命名演员"
        tags = data.get("tags") if isinstance(data.get("tags"), list) else []
        try:
            a_dur = float(data.get("audio_duration") or 0.0)
        except (TypeError, ValueError):
            a_dur = 0.0
        profile = [str(data.get(k) or "").strip() for k in ACTOR_PROFILE_FIELDS]
        cols = ", ".join(ACTOR_PROFILE_FIELDS)
        marks = ", ".join("?" for _ in ACTOR_PROFILE_FIELDS)
        updates = ",\n                    ".join(f"{k} = excluded.{k}" for k in ACTOR_PROFILE_FIELDS)
        with self._lock:
            existing = self._conn.execute("SELECT created_at FROM actors WHERE id = ?", (aid,)).fetchone()
            created_at = existing["created_at"] if existing else now
            self._conn.execute(
                f"""
                INSERT INTO actors (id, name, persona, image_filename, audio_filename, audio_duration,
                                    tags_json, created_at, updated_at, {cols})
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, {marks})
                ON CONFLICT(id) DO UPDATE SET
                    name = excluded.name,
                    persona = excluded.persona,
                    image_filename = excluded.image_filename,
                    audio_filename = excluded.audio_filename,
                    audio_duration = excluded.audio_duration,
                    tags_json = excluded.tags_json,
                    updated_at = excluded.updated_at,
                    {updates}
                """,
                (
                    aid, name, str(data.get("persona") or ""),
                    str(data.get("image_filename") or ""), str(data.get("audio_filename") or ""),
                    a_dur, _json_dumps(tags), created_at, now, *profile,
                ),
            )
            self._conn.commit()
            row = self._conn.execute("SELECT * FROM actors WHERE id = ?", (aid,)).fetchone()
        return self._row_to_actor(row)

    def delete_actor(self, actor_id):
        with self._lock:
            cur = self._conn.execute("DELETE FROM actors WHERE id = ?", (actor_id,))
            self._conn.commit()
            return cur.rowcount > 0

    # -------------------- SFX (音效库) --------------------

    @staticmethod
    def _row_to_sfx(row):
        if row is None:
            return None
        return {
            "id": row["id"],
            "name": row["name"],
            "category": row["category"] or "prop",
            "description": row["description"] or "",
            "filename": row["filename"],
            "duration": float(row["duration"] or 0.0),
            "default_volume": float(row["default_volume"] or 1.35),
            "created_at": row["created_at"],
        }

    def list_sfx(self):
        with self._lock:
            rows = self._conn.execute("SELECT * FROM sfx_assets ORDER BY created_at ASC").fetchall()
        return [self._row_to_sfx(r) for r in rows]

    def get_sfx(self, sfx_id):
        with self._lock:
            row = self._conn.execute("SELECT * FROM sfx_assets WHERE id = ?", (sfx_id,)).fetchone()
        return self._row_to_sfx(row)

    def count_sfx(self):
        with self._lock:
            return int(self._conn.execute("SELECT COUNT(*) FROM sfx_assets").fetchone()[0])

    def upsert_sfx(self, data):
        now = time.time()
        sid = (str(data.get("id") or "")).strip() or f"sfx_{uuid.uuid4().hex[:10]}"
        try:
            dur = float(data.get("duration") or 0.0)
        except (TypeError, ValueError):
            dur = 0.0
        try:
            vol = float(data.get("default_volume") if data.get("default_volume") is not None else 1.35)
        except (TypeError, ValueError):
            vol = 1.35
        with self._lock:
            existing = self._conn.execute("SELECT created_at FROM sfx_assets WHERE id = ?", (sid,)).fetchone()
            created_at = existing["created_at"] if existing else now
            self._conn.execute(
                """
                INSERT INTO sfx_assets (id, name, category, description, filename, duration, default_volume, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    name = excluded.name,
                    category = excluded.category,
                    description = excluded.description,
                    filename = excluded.filename,
                    duration = excluded.duration,
                    default_volume = excluded.default_volume
                """,
                (
                    sid, (str(data.get("name") or "")).strip() or "未命名音效",
                    str(data.get("category") or "prop"), str(data.get("description") or ""),
                    str(data.get("filename") or ""), dur, vol, created_at,
                ),
            )
            self._conn.commit()
            row = self._conn.execute("SELECT * FROM sfx_assets WHERE id = ?", (sid,)).fetchone()
        return self._row_to_sfx(row)

    def delete_sfx(self, sfx_id):
        with self._lock:
            cur = self._conn.execute("DELETE FROM sfx_assets WHERE id = ?", (sfx_id,))
            self._conn.commit()
            return cur.rowcount > 0

    # -------------------- Studio Settings (键值配置) --------------------

    def get_setting(self, key, default=None):
        with self._lock:
            row = self._conn.execute("SELECT value FROM studio_settings WHERE key = ?", (key,)).fetchone()
        if row is None or row["value"] is None:
            return default
        return row["value"]

    def get_all_settings(self):
        with self._lock:
            rows = self._conn.execute("SELECT key, value FROM studio_settings").fetchall()
        return {r["key"]: r["value"] for r in rows}

    def set_setting(self, key, value):
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO studio_settings (key, value, updated_at) VALUES (?, ?, ?)
                ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at
                """,
                (key, None if value is None else str(value), time.time()),
            )
            self._conn.commit()

    # -------------------- Agent Messages (导演对话) --------------------

    @staticmethod
    def _row_to_agent_msg(row):
        meta = _json_loads(row["meta_json"], {})
        return {
            "id": row["id"],
            "project_id": row["project_id"],
            "role": row["role"],
            "content": row["content"] or "",
            "meta": meta if isinstance(meta, dict) else {},
            "created_at": row["created_at"],
        }

    def add_agent_message(self, project_id, role, content="", meta=None):
        mid = f"msg_{uuid.uuid4().hex[:12]}"
        now = time.time()
        with self._lock:
            self._conn.execute(
                "INSERT INTO agent_messages (id, project_id, role, content, meta_json, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                (mid, project_id or "", role, content or "", _json_dumps(meta or {}), now),
            )
            self._conn.commit()
        return {"id": mid, "project_id": project_id or "", "role": role, "content": content or "",
                "meta": meta or {}, "created_at": now}

    def update_agent_message_meta(self, msg_id, meta):
        with self._lock:
            cur = self._conn.execute(
                "UPDATE agent_messages SET meta_json = ? WHERE id = ?", (_json_dumps(meta or {}), msg_id)
            )
            self._conn.commit()
            return cur.rowcount > 0

    def list_agent_messages(self, project_id, limit=200):
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM agent_messages WHERE project_id = ? ORDER BY created_at ASC LIMIT ?",
                (project_id or "", int(limit)),
            ).fetchall()
        return [self._row_to_agent_msg(r) for r in rows]

    def clear_agent_messages(self, project_id):
        with self._lock:
            cur = self._conn.execute("DELETE FROM agent_messages WHERE project_id = ?", (project_id or "",))
            self._conn.commit()
            return cur.rowcount
