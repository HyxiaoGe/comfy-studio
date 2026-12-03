#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Comfy Studio 全局「剧组资产库」工具集（纯 Python 标准库 + 系统 ffmpeg）：
- 受保护媒体目录初始化与启动种子迁移（演员库 / 音效库）
- 影视片段一键截取定妆照
- 单镜音效混音：基于 100ms RMS 能量窗口自动避让台词，始终以 __raw.mp4 干净底片重混
"""

import math
import os
import shutil
import subprocess
import tempfile
import time
from array import array

from core.ffmpeg_composer import has_ffmpeg, probe_media_info

ACTOR_SUBDIR = "actors"
SFX_SUBDIR = "sfx"
STAGING_SUBDIR = "_staging"

SEED_SFX = [
    {
        "id": "sfx_brass_bell",
        "src": "brass_bell.wav",
        "name": "叮叮叔原声按铃（单次）",
        "category": "prop",
        "description": "《绝命毒师》叮叮叔 3120Hz 高频清脆银铜按铃单声（适合按指定间隔连点混音）",
        "default_volume": 1.35,
    },
    {
        "id": "sfx_hector_bell_rapid",
        "src": "hector_bell_rapid.wav",
        "name": "叮叮叔原声急促连按",
        "category": "prop",
        "description": "《绝命毒师》叮叮叔原片连续狂按桌面铃铛实录（已滤除低频背景配乐与人声）",
        "default_volume": 1.30,
    },
]

SEED_ACTORS = [
    {
        "id": "actor_laobai",
        "name": "老白",
        "image": "BB-S5B-Walt-590_dd178cfd.webp",
        "audio": "walt_ref.wav",
        "persona": "沉稳冷峻、说话克制严谨、冷幽默权威感（Walter White / Heisenberg 风格）",
    },
    {
        "id": "actor_xiaofen",
        "name": "小粉",
        "image": "Jesse_Season_5B_41ed9fda.webp",
        "audio": "jesse_ref.wav",
        "persona": "美式街头青年口吻，常带 Yo / man，情绪直率外放（Jesse Pinkman 风格）",
    },
    {
        "id": "actor_tuku",
        "name": "图库",
        "image": "Tuco_Salamanca.webp",
        "audio": "tuco_ref.wav",
        "persona": "暴躁神经质、极度亢奋易怒、口头禅 Tight! Tight! Tight!（Tuco Salamanca 风格）",
    },
    {
        "id": "actor_dingdingshu",
        "name": "叮叮叔",
        "image": "TioSalamanca.webp",
        "audio": "",
        "persona": "坐轮椅的倔强老人，从不开口说话，只靠瞪眼撇嘴和狂按桌上的黄铜铃表达警告或催促（Hector Tio Salamanca）",
    },
]


def asset_dirs(assets_root):
    return {
        "actors": os.path.join(assets_root, ACTOR_SUBDIR),
        "sfx": os.path.join(assets_root, SFX_SUBDIR),
        "staging": os.path.join(assets_root, STAGING_SUBDIR),
    }


def ensure_asset_dirs(assets_root):
    dirs = asset_dirs(assets_root)
    for d in dirs.values():
        os.makedirs(d, exist_ok=True)
    return dirs


def _copy_if_needed(src, dst):
    if not os.path.isfile(dst):
        shutil.copy2(src, dst)
    return dst


def seed_assets(store, assets_root, presets_sfx_dir, images_dir, audio_dir):
    """幂等启动种子迁移：空表时自动预置音效库与 4 位演员（缺失的本地文件静默跳过）。"""
    dirs = ensure_asset_dirs(assets_root)
    report = {"sfx": [], "actors": []}
    if store.count_sfx() == 0 and presets_sfx_dir and os.path.isdir(presets_sfx_dir):
        for item in SEED_SFX:
            src = os.path.join(presets_sfx_dir, item["src"])
            if not os.path.isfile(src):
                continue
            dst = _copy_if_needed(src, os.path.join(dirs["sfx"], item["src"]))
            info = probe_media_info(dst)
            store.upsert_sfx({
                "id": item["id"],
                "name": item["name"],
                "category": item["category"],
                "description": item["description"],
                "filename": item["src"],
                "duration": round(float(info.get("duration") or 0.0), 3),
                "default_volume": item["default_volume"],
            })
            report["sfx"].append(item["id"])

    if store.count_actors() == 0:
        for item in SEED_ACTORS:
            img_src = os.path.join(images_dir or "", item["image"])
            if not item["image"] or not os.path.isfile(img_src):
                continue
            _copy_if_needed(img_src, os.path.join(dirs["actors"], item["image"]))
            audio_fn = ""
            audio_dur = 0.0
            if item["audio"]:
                a_src = os.path.join(audio_dir or "", item["audio"])
                if os.path.isfile(a_src):
                    dst = _copy_if_needed(a_src, os.path.join(dirs["actors"], item["audio"]))
                    audio_fn = item["audio"]
                    audio_dur = round(float(probe_media_info(dst).get("duration") or 0.0), 2)
            store.upsert_actor({
                "id": item["id"],
                "name": item["name"],
                "persona": item["persona"],
                "image_filename": item["image"],
                "audio_filename": audio_fn,
                "audio_duration": audio_dur,
            })
            report["actors"].append(item["id"])
    # 美剧题材的种子演员统一归到「美剧同人」分组（只补空值，不覆盖用户的修改）
    for item in SEED_ACTORS:
        cur = store.get_actor(item["id"])
        if cur and not cur.get("genre"):
            cur["genre"] = "美剧同人"
            store.upsert_actor(cur)
    # 叮叮叔从不开口，他的「声音」就是桌上的铜铃：默认关联急促连按铃声（只补空值）
    ding = store.get_actor("actor_dingdingshu")
    if ding and not ding.get("signature_sfx_id"):
        for sid in ("sfx_hector_bell_rapid", "sfx_brass_bell"):
            if store.get_sfx(sid):
                ding["signature_sfx_id"] = sid
                store.upsert_actor(ding)
                break
    return report


# 花钱生成的 AI 候选（定妆照 / 设计音色 / 画风对比）保留更久，避免没入库就被清掉
PAID_STAGING_PREFIXES = ("portrait_", "stylecmp_", "voice_vd_")  # 含同名 .json 来源记录
PAID_STAGING_MAX_AGE = 7 * 86400


def prune_staging(staging_dir, max_age_sec=86400, paid_max_age_sec=PAID_STAGING_MAX_AGE):
    removed = 0
    if not staging_dir or not os.path.isdir(staging_dir):
        return 0
    now = time.time()
    for fn in os.listdir(staging_dir):
        fp = os.path.join(staging_dir, fn)
        cutoff = now - (paid_max_age_sec if fn.startswith(PAID_STAGING_PREFIXES) else max_age_sec)
        try:
            if os.path.isfile(fp) and os.path.getmtime(fp) < cutoff:
                os.remove(fp)
                removed += 1
        except OSError:
            pass
    return removed


def _run(cmd, timeout=180):
    r = subprocess.run(cmd, capture_output=True, timeout=timeout)
    if r.returncode != 0:
        err = (r.stderr or b"").decode("utf-8", "replace")
        raise RuntimeError(err[-800:] or "ffmpeg 执行失败")
    return r


def extract_still_frame(src_path, out_path, frame_sec=0.0):
    """从源视频指定秒数截取一帧高清定妆照。"""
    if not has_ffmpeg():
        raise RuntimeError("未检测到 ffmpeg，无法截帧")
    if not os.path.isfile(src_path):
        raise FileNotFoundError(f"找不到源视频：{src_path}")
    try:
        sec = max(0.0, float(frame_sec or 0.0))
    except (TypeError, ValueError):
        sec = 0.0
    info = probe_media_info(src_path)
    dur = float(info.get("duration") or 0.0)
    if dur > 0.2 and sec > dur - 0.05:
        sec = max(0.0, dur - 0.1)
    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    _run(["ffmpeg", "-y", "-ss", f"{sec:.3f}", "-i", src_path, "-frames:v", "1", "-q:v", "2", out_path])
    if not os.path.isfile(out_path) or os.path.getsize(out_path) == 0:
        raise RuntimeError("截帧失败：未生成图片（请检查秒数是否超出视频长度）")
    return {"path": out_path, "frame_sec": round(sec, 3)}


# -------------------- RMS 能量分析与音效自动避让 --------------------

def compute_rms_windows(media_path, win_ms=100, sample_rate=8000):
    """解码为 8kHz 单声道 s16le，按窗口计算归一化 RMS（0~1）。无音轨返回空列表。"""
    info = probe_media_info(media_path)
    if not info.get("has_audio"):
        return []
    r = subprocess.run(
        ["ffmpeg", "-v", "error", "-i", media_path, "-vn", "-ac", "1", "-ar", str(sample_rate),
         "-f", "s16le", "-acodec", "pcm_s16le", "-"],
        capture_output=True,
        timeout=120,
    )
    if r.returncode != 0:
        return []
    pcm = array("h")
    raw = r.stdout or b""
    if len(raw) % 2:
        raw = raw[:-1]
    pcm.frombytes(raw)
    win = max(1, int(sample_rate * win_ms / 1000))
    out = []
    for i in range(0, len(pcm), win):
        chunk = pcm[i:i + win]
        if not chunk:
            break
        acc = 0
        for v in chunk:
            acc += v * v
        out.append(math.sqrt(acc / len(chunk)) / 32768.0)
    return out


def plan_sfx_timestamps(rms, sfx_duration=0.3, video_duration=5.0, win_ms=100):
    """
    在片头首段高能量（台词）之前的低能量区放置 1 个音效点，
    并在最后一段台词结束后的安静间隙放置 1~2 个音效点。返回毫秒列表。
    """
    vid_ms = int(max(0.5, float(video_duration or 5.0)) * 1000)
    sfx_ms = int(max(0.05, float(sfx_duration or 0.3)) * 1000)
    if not rms:
        return [180, 390] if sfx_ms < 800 else [180]
    sorted_vals = sorted(rms)
    median = sorted_vals[len(sorted_vals) // 2]
    thresh = max(0.02, median * 0.6) if median > 0.02 else 0.02
    loud = [i for i, v in enumerate(rms) if v >= max(thresh, 0.035)]
    if not loud:
        return [180, 390] if sfx_ms < 800 else [180]
    first_loud_ms = loud[0] * win_ms
    last_loud_end_ms = (loud[-1] + 1) * win_ms
    stamps = []
    # 片头安静区：至少能容纳音效主体（取 min(sfx, 350ms)）
    head_need = min(sfx_ms, 350)
    if first_loud_ms - 120 >= head_need:
        stamps.append(max(80, min(180, first_loud_ms - head_need - 60)))
    # 片尾台词结束后的安静间隙
    tail_start = last_loud_end_ms + 150
    tail_room = vid_ms - tail_start - 80
    if tail_room >= min(sfx_ms, 300):
        stamps.append(tail_start)
        if sfx_ms < 600 and tail_room >= sfx_ms + 260:
            stamps.append(tail_start + max(210, int(sfx_ms * 0.8)))
    if not stamps:
        # 全片台词无空隙：贴片头放置 1 个
        stamps.append(120)
    return sorted(set(int(s) for s in stamps))


def raw_backup_path(video_path):
    stem, ext = os.path.splitext(video_path)
    return f"{stem}__raw{ext or '.mp4'}"


def mix_sfx_into_video(video_path, sfx_path, timestamps_ms, volume=1.55):
    """
    非破坏性音效混音：首次自动备份干净原片 `<stem>__raw.mp4`，此后每次混音都基于 __raw 底片，
    视频流无损拷贝，音频 amix(normalize=0)+alimiter 后原地覆盖原文件名（更新 mtime）。
    """
    if not has_ffmpeg():
        raise RuntimeError("未检测到 ffmpeg，无法混音")
    if not os.path.isfile(video_path):
        raise FileNotFoundError(f"找不到镜头视频：{video_path}")
    if not os.path.isfile(sfx_path):
        raise FileNotFoundError(f"找不到音效文件：{sfx_path}")
    raw_path = raw_backup_path(video_path)
    if not os.path.isfile(raw_path):
        shutil.copy2(video_path, raw_path)
    stamps = [max(0, int(t)) for t in (timestamps_ms or []) if isinstance(t, (int, float))][:12]
    if not stamps:
        raise ValueError("没有可用的音效时间点")
    try:
        vol = max(0.05, min(4.0, float(volume)))
    except (TypeError, ValueError):
        vol = 1.55
    info = probe_media_info(raw_path)
    has_a = bool(info.get("has_audio"))
    dur = max(0.5, float(info.get("duration") or 5.0))

    cmd = ["ffmpeg", "-y", "-i", raw_path]
    base_idx = 0
    if not has_a:
        cmd += ["-f", "lavfi", "-t", f"{dur:.3f}", "-i", "anullsrc=channel_layout=stereo:sample_rate=48000"]
        base_idx = 1
    first_sfx_input = base_idx + 1 if not has_a else 1
    for _ in stamps:
        cmd += ["-i", sfx_path]
    parts = []
    labels = []
    for k, t in enumerate(stamps):
        in_idx = first_sfx_input + k
        lab = f"s{k}"
        parts.append(
            f"[{in_idx}:a]aformat=sample_rates=48000:channel_layouts=stereo,"
            f"adelay={t}|{t},volume={vol:.3f}[{lab}]"
        )
        labels.append(f"[{lab}]")
    parts.append(f"[{base_idx}:a]aformat=sample_rates=48000:channel_layouts=stereo[base]")
    parts.append(
        f"[base]{''.join(labels)}amix=inputs={len(labels) + 1}:duration=first:dropout_transition=0:normalize=0,"
        f"alimiter=limit=0.95[aout]"
    )
    out_dir = os.path.dirname(os.path.abspath(video_path))
    fd, tmp_out = tempfile.mkstemp(prefix=".mix_", suffix=".mp4", dir=out_dir)
    os.close(fd)
    try:
        cmd += [
            "-filter_complex", ";".join(parts),
            "-map", "0:v:0", "-map", "[aout]",
            "-c:v", "copy", "-c:a", "aac", "-b:a", "192k",
            "-t", f"{dur:.3f}", "-movflags", "+faststart", tmp_out,
        ]
        _run(cmd, timeout=240)
        os.replace(tmp_out, video_path)
        os.utime(video_path, None)
    finally:
        if os.path.exists(tmp_out):
            try:
                os.remove(tmp_out)
            except OSError:
                pass
    return {"path": video_path, "raw_path": raw_path, "timestamps_ms": stamps, "volume": vol}
