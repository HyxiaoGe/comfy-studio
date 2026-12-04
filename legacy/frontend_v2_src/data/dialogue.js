// 结构化对白：`[Character A] -> [Character B]: text | [Character B]: text`
// 与 core/video_runner.plan_h3_shot_dialogue / core/prompt_rules 的解析口径保持一致。

const SPLIT_RE = /\s*(?:\||\n)+\s*/;
const HEAD_RE = /^([^:：]{1,64}?)\s*[:：]\s*([\s\S]*)$/;
const SLOT_RE = /^\[?\s*(?:Character|Role|角色)\s*(\d+)\s*\]?$/i;
const CJK_RE = /[\u4e00-\u9fff]/g;
const CJK_TEST = /[\u4e00-\u9fff]/;
const EN_WORD_RE = /[A-Za-z][A-Za-z'’-]*/g;

export function resolveSlot(token, refs = []) {
  const tok = (token || '').trim();
  if (!tok) return null;
  const m = SLOT_RE.exec(tok);
  if (m) return Number(m[1]);
  const idx = refs.findIndex((r) => (r?.name || '').trim() && r.name.trim() === tok);
  return idx >= 0 ? idx + 1 : null;
}

export function parseDialogue(text, refs = []) {
  const raw = (text || '').trim();
  if (!raw) return [];
  return raw
    .split(SPLIT_RE)
    .map((seg) => seg.trim())
    .filter(Boolean)
    .map((seg) => {
      const m = HEAD_RE.exec(seg);
      if (m) {
        const parts = m[1].trim().split(/\s*(?:->|→)\s*/);
        const speaker = resolveSlot(parts[0], refs);
        if (speaker) {
          const target = parts.length > 1 ? resolveSlot(parts.slice(1).join('->'), refs) : null;
          return { speaker, target: target && target !== speaker ? target : null, text: m[2].trim() };
        }
      }
      return { speaker: null, target: null, text: seg };
    });
}

export function serializeDialogue(turns = []) {
  return turns
    .filter((t) => (t?.text || '').trim())
    .map((t) => {
      const body = t.text.trim();
      if (!t.speaker) return body;
      if (t.target && t.target !== t.speaker) {
        return `[Character ${t.speaker}] -> [Character ${t.target}]: ${body}`;
      }
      return `[Character ${t.speaker}]: ${body}`;
    })
    .join(' | ');
}

export function estimateLoad(text) {
  const turns = parseDialogue(text).filter((t) => CJK_TEST.test(t.text) || /[A-Za-z]/.test(t.text));
  const joined = turns.map((t) => t.text).join(' ');
  const zhChars = (joined.match(CJK_RE) || []).length;
  const enWords = (joined.replace(CJK_RE, ' ').match(EN_WORD_RE) || []).length;
  const speakers = new Set(turns.map((t) => t.speaker).filter(Boolean)).size;
  return { zhChars, enWords, turns: turns.length, speakers };
}

// 与 core/prompt_rules.recommend_duration 一致：只增不减
export function recommendDuration(text, current = 5, maxSec = 10) {
  const cur = Math.round(Number(current) || 5);
  const load = estimateLoad(text);
  if (!load.turns || (!load.enWords && !load.zhChars)) return Math.min(maxSec, cur);
  let rec;
  if (load.zhChars > load.enWords) {
    rec = Math.max(5, Math.ceil(load.zhChars / 3.4 - 1e-6));
  } else {
    const w = load.enWords;
    rec = w <= 12 ? 5 : w <= 15 ? 6 : w <= 18 ? 7 : 8;
  }
  if (load.speakers >= 2 || load.turns >= 2) rec = Math.max(rec, 6);
  return Math.min(maxSec, Math.max(cur, rec));
}

// 本镜出场演员：prompt / videoPrompt / dialogue 中的 [Character N]，或 sceneZh 中的中文名
export function detectShotActors(shot, refs = []) {
  const hay = `${shot?.prompt || ''} ${shot?.videoPrompt || ''} ${shot?.dialogue || ''}`;
  const zh = shot?.sceneZh || '';
  const out = new Set();
  refs.forEach((r, idx) => {
    const n = idx + 1;
    if (new RegExp(`\\[\\s*Character\\s*${n}\\s*\\]`, 'i').test(hay)) out.add(n);
    const name = (r?.name || '').trim();
    if (name && (zh.includes(name) || hay.includes(name))) out.add(n);
  });
  return out;
}
