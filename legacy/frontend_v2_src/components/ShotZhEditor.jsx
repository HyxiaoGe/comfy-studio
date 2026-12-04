import { useEffect, useMemo, useState } from 'react';
import { ArrowRight, Captions, Clapperboard, Languages, Loader2, Mic, Plus, RefreshCw, Wand2 } from 'lucide-react';
import { DURATION_OPTIONS, MOTION_OPTIONS } from '../data/presets';
import {
  detectShotActors,
  estimateLoad,
  parseDialogue,
  recommendDuration,
  serializeDialogue,
} from '../data/dialogue';
import AutoGrowTextarea from './ui/AutoGrowTextarea';
import Collapsible from './ui/Collapsible';
import PromptTagsField from './ui/PromptTagsField';
import SegmentedControl from './ui/SegmentedControl';
import SelectDropdown from './ui/SelectDropdown';

const MAX_TURNS = 2;

function ActorStrip({ refImages, active, onToggle }) {
  if (!refImages.length) return null;
  return (
    <div className="flex flex-wrap items-center gap-1.5">
      <span className="text-[10px] text-slate-500 mr-0.5">出场</span>
      {refImages.map((r, idx) => {
        const n = idx + 1;
        const on = active.has(n);
        return (
          <button
            key={r.id || idx}
            type="button"
            onClick={() => onToggle?.(r, on)}
            title={on ? `从本镜画面描述中移除「${r.name}」` : `把「${r.name}」加入本镜画面描述`}
            className={`inline-flex items-center gap-1 rounded-full border pl-0.5 pr-2 py-0.5 text-[10.5px] cursor-pointer transition-colors ${
              on
                ? 'border-emerald-400/60 bg-emerald-500/15 text-emerald-100'
                : 'border-slate-700/80 bg-[#090d14] text-slate-500 hover:text-slate-300'
            }`}
          >
            <img
              src={`/results/${encodeURIComponent(r.filename)}`}
              alt={r.name}
              className={`w-4 h-4 rounded-full object-cover ${on ? '' : 'opacity-50 grayscale'}`}
            />
            <span>{r.name || `角色${n}`}</span>
          </button>
        );
      })}
    </div>
  );
}

function DialogueEditor({ value, refImages, dialogueMode, duration, onChange, onChangeDuration }) {
  const [turns, setTurns] = useState(() => parseDialogue(value, refImages));

  // 外部（Agent / 编译器）改写对白时重新解析；用户正在编辑的空台词轮次不会被冲掉
  useEffect(() => {
    if (serializeDialogue(turns) !== (value || '').trim()) {
      setTurns(parseDialogue(value, refImages));
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [value]);

  const emit = (next) => {
    setTurns(next);
    onChange?.(serializeDialogue(next));
  };

  const roleOptions = refImages.map((r, idx) => ({ value: idx + 1, label: r.name || `角色${idx + 1}` }));
  const load = estimateLoad(value);
  const rec = recommendDuration(value, duration);
  const isZh = dialogueMode === 'dialogue_zh' || load.zhChars > load.enWords;

  return (
    <div className="rounded-xl border border-emerald-500/30 bg-emerald-950/15 p-2.5 space-y-2">
      <div className="flex items-center justify-between gap-2">
        <span className="inline-flex items-center gap-1 text-[11px] font-semibold text-emerald-300">
          <Mic className="w-3 h-3 text-emerald-400" />
          <span>角色对白（{isZh ? '中文原声' : '英文原声'}）</span>
        </span>
        {turns.length < MAX_TURNS ? (
          <button
            type="button"
            onClick={() =>
              setTurns((prev) => {
                const last = prev[prev.length - 1];
                const guess = last?.target || (last?.speaker === 1 ? 2 : 1);
                return [...prev, { speaker: roleOptions.length ? Math.min(guess, roleOptions.length) : null, target: last?.speaker || null, text: '' }];
              })
            }
            className="inline-flex items-center gap-0.5 text-[10.5px] text-emerald-300/80 hover:text-emerald-100 cursor-pointer"
          >
            <Plus className="w-3 h-3" />
            <span>{turns.length ? '接一句' : '加台词'}</span>
          </button>
        ) : null}
      </div>

      {turns.length === 0 ? (
        <p className="text-[11px] text-slate-500">本镜无台词（只保留环境音与表演）</p>
      ) : (
        turns.map((t, i) => (
          <div key={i} className="space-y-1">
            <div className="flex items-center gap-1.5 flex-wrap">
              <SelectDropdown
                size="sm"
                className="w-[118px]"
                value={t.speaker ?? '__none__'}
                onChange={(v) => {
                  if (v === '__remove__') {
                    emit(turns.filter((_, j) => j !== i));
                    return;
                  }
                  const sp = v === '__none__' ? null : Number(v);
                  emit(turns.map((x, j) => (j === i ? { ...x, speaker: sp, target: x.target === sp ? null : x.target } : x)));
                }}
                options={[
                  { value: '__remove__', label: '无台词' },
                  ...(t.speaker ? [] : [{ value: '__none__', label: '（未指定）' }]),
                  ...roleOptions,
                ]}
              />
              <ArrowRight className="w-3 h-3 text-slate-500" />
              <SelectDropdown
                size="sm"
                className="w-[118px]"
                value={t.target ?? 0}
                onChange={(v) => {
                  const tg = Number(v) || null;
                  emit(turns.map((x, j) => (j === i ? { ...x, target: tg } : x)));
                }}
                options={[
                  { value: 0, label: '不指定' },
                  ...roleOptions.filter((o) => o.value !== t.speaker),
                ]}
              />
              <span className="text-[10px] text-slate-500">说</span>
            </div>
            <AutoGrowTextarea
              minHeight={34}
              value={t.text}
              onChange={(e) => emit(turns.map((x, j) => (j === i ? { ...x, text: e.target.value } : x)))}
              placeholder={isZh ? '台词（如：你看这面糊的摊法！）' : 'Line (e.g. What is it, Tio?)'}
              className="w-full rounded-lg border border-emerald-500/25 bg-[#090d14]/70 px-2.5 py-1.5 text-[13px] text-emerald-50 placeholder-slate-500 focus:outline-none focus:border-emerald-400 leading-relaxed"
            />
          </div>
        ))
      )}

      {load.turns > 0 ? (
        <div className="flex items-center justify-between gap-2 text-[10.5px]">
          <span className="text-slate-500 tabular-nums">
            {isZh ? `${load.zhChars} 字` : `${load.enWords} 词`} · {load.turns} 句 · 当前 {duration}s
          </span>
          {rec > Number(duration) ? (
            <button
              type="button"
              onClick={() => onChangeDuration?.(rec)}
              className="rounded border border-amber-500/40 bg-amber-500/10 px-1.5 py-0.5 text-amber-200 hover:bg-amber-500/20 cursor-pointer"
            >
              台词较长，建议点此改为 {rec} 秒
            </button>
          ) : (
            <span className="text-emerald-400/70">时长足够说完</span>
          )}
        </div>
      ) : null}
    </div>
  );
}

export default function ShotZhEditor({
  shot,
  refImages = [],
  dialogueMode = 'narration',
  isVideoMode = false,
  showTiming = true,
  llmConfigured = false,
  compiling = false,
  videoPromptEnabled = true,
  onChangeSceneZh,
  onChangeDialogue,
  onChangeNarration,
  onChangeDuration,
  onChangeMotion,
  onChangePrompt,
  onChangeVideoPrompt,
  onRecompile,
  onExtractZh,
  narrationAddon = null,
}) {
  const active = useMemo(() => detectShotActors(shot, refImages), [shot, refImages]);
  const sceneZh = shot.sceneZh || '';
  const legacy = !sceneZh.trim() && Boolean((shot.prompt || '').trim());
  const showDialogue = dialogueMode !== 'narration' || Boolean((shot.dialogue || '').trim());

  const toggleActor = (ref, on) => {
    const name = (ref.name || '').trim();
    if (!name) return;
    if (on) {
      const next = sceneZh
        .split(name)
        .join('')
        .replace(/[、，,]{2,}/g, '、')
        .replace(/^[、，,\s]+|[、，,\s]+$/g, '');
      onChangeSceneZh?.(next);
    } else {
      onChangeSceneZh?.(sceneZh.trim() ? `${sceneZh.trim()}，${name}也在画面中` : `${name}`);
    }
  };

  return (
    <div className="flex flex-col gap-2.5 min-w-0">
      <div className="flex items-center justify-between gap-2 flex-wrap">
        <ActorStrip refImages={refImages} active={active} onToggle={toggleActor} />
        {shot.promptDirty ? (
          <span className="rounded-full border border-amber-500/40 bg-amber-500/10 px-2 py-0.5 text-[10px] font-medium text-amber-200">
            待重编译英文
          </span>
        ) : null}
      </div>

      <div className="space-y-1">
        <div className="flex items-center justify-between gap-2">
          <label className="inline-flex items-center gap-1 text-[11px] font-medium text-cyan-300">
            <Clapperboard className="w-3 h-3 text-cyan-400" />
            <span>🎥 画面与动作（中文）</span>
          </label>
          {legacy && onExtractZh ? (
            <button
              type="button"
              disabled={!llmConfigured || compiling}
              onClick={onExtractZh}
              title={llmConfigured ? '根据已有英文提示词提取中文画面描述' : '未配置 DeepSeek Key'}
              className="inline-flex items-center gap-1 rounded-md border border-cyan-500/35 bg-cyan-500/10 hover:bg-cyan-500/20 disabled:opacity-45 px-1.5 py-0.5 text-[10.5px] text-cyan-200 cursor-pointer"
            >
              {compiling ? <Loader2 className="w-3 h-3 animate-spin" /> : <Languages className="w-3 h-3" />}
              <span>AI 提取中文画面描述</span>
            </button>
          ) : null}
        </div>
        <div className="rounded-xl border border-cyan-500/25 focus-within:border-cyan-400 bg-[#0c121e]/90 transition-colors">
          <AutoGrowTextarea
            minHeight={52}
            value={sceneZh}
            onChange={(e) => onChangeSceneZh?.(e.target.value)}
            placeholder={
              legacy && (shot.narration || '').trim()
                ? `（旧项目暂无中文画面）字幕参考：${shot.narration.trim().slice(0, 60)}`
                : '用大白话写这一镜：在哪里、谁在画面里、正在做什么动作（如：午后四合院木桌旁，图库把冒热气的煎饼举到嘴边，叮叮叔瞪眼狂按铜铃）'
            }
            className="w-full bg-transparent px-3 py-2 text-[13.5px] text-slate-100 placeholder-slate-500 focus:outline-none leading-relaxed"
          />
        </div>
      </div>

      {showDialogue && onChangeDialogue ? (
        <DialogueEditor
          value={shot.dialogue || ''}
          refImages={refImages}
          dialogueMode={dialogueMode}
          duration={Number(shot.duration) || 5}
          onChange={onChangeDialogue}
          onChangeDuration={onChangeDuration}
        />
      ) : null}

      <div className="space-y-1">
        <div className="flex items-center justify-between gap-2">
          <label className="inline-flex items-center gap-1 text-[11px] font-medium text-indigo-300">
            <Captions className="w-3 h-3" />
            <span>{showDialogue ? '中文字幕（烧录底部）' : '中文旁白 / 字幕'}</span>
          </label>
          {narrationAddon}
        </div>
        <div className="rounded-xl border border-indigo-500/25 focus-within:border-indigo-400 bg-[#0c121e]/90 transition-colors">
          <AutoGrowTextarea
            minHeight={40}
            value={shot.narration || ''}
            onChange={(e) => onChangeNarration?.(e.target.value)}
            placeholder={showDialogue ? '与台词对应的精炼中文字幕…' : '这一镜的口语化中文旁白…'}
            className="w-full bg-transparent px-3 py-2 text-[13px] text-slate-100 placeholder-slate-500 focus:outline-none leading-relaxed"
          />
        </div>
      </div>

      {showTiming ? (
        <div className="flex items-center gap-2.5 flex-wrap">
          <div className="flex items-center gap-1.5">
            <span className="text-[11px] text-slate-400 font-medium">秒数</span>
            <SegmentedControl
              size="xs"
              variant="subtle"
              value={Number(shot.duration) || 5}
              onChange={onChangeDuration}
              options={DURATION_OPTIONS}
            />
          </div>
          {onChangeMotion ? (
            <div className="flex items-center gap-1.5">
              <span className="text-[11px] text-slate-400 font-medium">运镜</span>
              <SelectDropdown
                size="sm"
                className="w-[130px]"
                value={shot.motion}
                onChange={onChangeMotion}
                options={MOTION_OPTIONS}
              />
            </div>
          ) : null}
        </div>
      ) : null}

      <Collapsible
        title={
          <span className="inline-flex items-center gap-1.5">
            <span>高级：底层英文 Prompt（自动编译）</span>
            {shot.promptDirty ? <span className="w-1.5 h-1.5 rounded-full bg-amber-400" /> : null}
          </span>
        }
        icon={Wand2}
      >
        <div className="space-y-2 pt-1.5">
          <div className="flex items-center justify-between gap-2">
            <span className="text-[10.5px] text-slate-500">
              {shot.promptDirty ? '中文已修改，生成前会自动重编译；也可立即编译查看' : '英文提示词与中文描述已同步'}
            </span>
            {onRecompile ? (
              <button
                type="button"
                disabled={!llmConfigured || compiling || (!sceneZh.trim() && !(shot.dialogue || '').trim())}
                onClick={onRecompile}
                className="inline-flex items-center gap-1 rounded-md border border-blue-500/40 bg-blue-500/15 hover:bg-blue-500/25 disabled:opacity-45 px-2 py-0.5 text-[10.5px] text-blue-100 cursor-pointer"
              >
                {compiling ? <Loader2 className="w-3 h-3 animate-spin" /> : <RefreshCw className="w-3 h-3" />}
                <span>立即从中文重编译</span>
              </button>
            ) : null}
          </div>
          <PromptTagsField
            value={shot.prompt || ''}
            onChange={onChangePrompt}
            label={isVideoMode ? '英文镜头构图（prompt）' : '英文生图提示词（prompt）'}
            placeholder="英文画面描述（逗号分隔）…"
            highlightCamera
            compact
            minHeight={40}
          />
          {videoPromptEnabled && onChangeVideoPrompt ? (
            <div className="space-y-1">
              <span className="text-[11px] font-medium text-indigo-300">英文动作与音效（video_prompt）</span>
              <AutoGrowTextarea
                minHeight={40}
                value={shot.videoPrompt || ''}
                onChange={(e) => onChangeVideoPrompt(e.target.value)}
                placeholder="[0s-2s] ...; [2s-5s] ... Audio: crisp environmental foley"
                className="w-full rounded-lg border border-indigo-500/25 bg-[#090d14] px-2.5 py-1.5 text-xs text-slate-100 placeholder:text-slate-500 focus:border-indigo-400 focus:outline-none leading-relaxed"
              />
            </div>
          ) : null}
        </div>
      </Collapsible>
      {compiling ? (
        <div className="inline-flex items-center gap-1 text-[10.5px] text-blue-300">
          <Loader2 className="w-3 h-3 animate-spin" />
          <span>正在按 H3 铁律编译英文提示词…</span>
        </div>
      ) : null}
    </div>
  );
}
