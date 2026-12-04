// 项目保存：前端状态 → 服务端请求体，以及「只提交改动」的差异计算。
// 与 core/storage.py 的 diff_project / apply_project_changes 语义一致：
// 分镜按 uid 对齐，只发送值有变化的字段；缺失的字段视为 null；顺序只在与服务端默认结果不同时发送。
import { ASPECT_RATIOS } from './presets.js';

export const PROJECT_FIELDS = [
  'title', 'mode', 'dialogue_mode', 'prefix', 'negative_prompt', 'seed', 'width', 'height', 'ref_images',
];

export function toPayloadShot(s) {
  return {
    uid: s.uid,
    prompt: s.prompt,
    videoPrompt: s.videoPrompt || '',
    dialogue: s.dialogue || '',
    dialogueLang: s.dialogueLang || '',
    narration: s.narration || '',
    ttsFilename: s.ttsFilename || '',
    ttsDuration: s.ttsDuration || 0,
    motion: s.motion,
    duration: s.duration,
    filename: s.filename || '',
    imgVer: s.imgVer || 0,
    seed: s.seed ?? null,
    status: s.filename ? 'ready' : s.status === 'error' ? 'error' : 'idle',
    error: s.error || '',
    videoFilename: s.videoFilename || '',
    videoVer: s.videoVer || 0,
    videoDuration: s.videoDuration || 0,
    videoHasAudio: Boolean(s.videoHasAudio),
    videoSeed: s.videoSeed ?? null,
    videoMode: s.videoMode || '',
    useVideo: Boolean(s.videoFilename && (s.useVideo !== false || !s.filename)),
    videoStatus: s.videoFilename ? 'ready' : s.videoStatus === 'error' ? 'error' : 'idle',
    videoError: s.videoError || '',
    sceneZh: s.sceneZh || '',
    promptDirty: Boolean(s.promptDirty),
    ...(s.sfxMix ? { sfxMix: s.sfxMix } : {}),
  };
}

// state 为 App 的 stateRef.current 形状（projectId / title / aspectValue / shots / refImages …）
export function toPayload(state) {
  const asp = ASPECT_RATIOS.find((a) => a.value === state.aspectValue) || ASPECT_RATIOS[0];
  return {
    id: state.projectId || '',
    title: (state.title || '').trim() || '未命名分镜项目',
    mode: state.mode || 'storyboard',
    dialogue_mode: state.dialogueMode || 'narration',
    prefix: state.prefix || '',
    negative_prompt: state.negativePrompt || '',
    seed: Number.isFinite(state.seed) ? state.seed : 42,
    width: asp.width,
    height: asp.height,
    ref_images: state.refImages || [],
    shots: (state.shots || []).map(toPayloadShot),
  };
}

export function deepEqual(a, b) {
  if (a === b) return true;
  if (a === null || b === null || typeof a !== 'object' || typeof b !== 'object') {
    return (a ?? null) === (b ?? null);
  }
  if (Array.isArray(a) !== Array.isArray(b)) return false;
  if (Array.isArray(a)) return a.length === b.length && a.every((x, i) => deepEqual(x, b[i]));
  const keys = new Set([...Object.keys(a), ...Object.keys(b)]);
  for (const k of keys) {
    if (!deepEqual(a[k], b[k])) return false;
  }
  return true;
}

// base / cur 都是 toPayload 的结果。返回 PATCH /api/projects/<id> 请求体；没有改动时返回 null。
export function diffPayload(base, cur) {
  const fields = {};
  for (const k of PROJECT_FIELDS) {
    if (!deepEqual(base[k], cur[k])) fields[k] = cur[k];
  }
  const baseShots = new Map((base.shots || []).map((s) => [s.uid, s]));
  const curShots = (cur.shots || []).filter((s) => s && s.uid);
  const upsert = [];
  for (const s of curShots) {
    const old = baseShots.get(s.uid);
    if (!old) {
      upsert.push({ ...s });
      continue;
    }
    const changed = {};
    for (const k of new Set([...Object.keys(s), ...Object.keys(old)])) {
      if (k !== 'uid' && !deepEqual(s[k], old[k])) changed[k] = s[k] ?? null;
    }
    if (Object.keys(changed).length) upsert.push({ uid: s.uid, ...changed });
  }
  const curUids = curShots.map((s) => s.uid);
  const curSet = new Set(curUids);
  const del = [...baseShots.keys()].filter((u) => !curSet.has(u));
  const defaultOrder = [
    ...[...baseShots.keys()].filter((u) => curSet.has(u)),
    ...curUids.filter((u) => !baseShots.has(u)),
  ];
  const shots = {};
  if (upsert.length) shots.upsert = upsert;
  if (del.length) shots.delete = del;
  if (!deepEqual(curUids, defaultOrder)) shots.order = curUids;
  if (!Object.keys(fields).length && !Object.keys(shots).length) return null;
  return { fields, shots };
}
