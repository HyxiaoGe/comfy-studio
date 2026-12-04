// AI 一键生成 / 替换全部分镜
import { Loader2, Sparkles } from 'lucide-react';
import { DIALOGUE_MODES, IDEA_SUGGESTIONS } from '../../data/presets';
import AutoGrowTextarea from '../ui/AutoGrowTextarea';
import SegmentedControl from '../ui/SegmentedControl';
import StoryScopeControl from '../ui/StoryScopeControl';

export default function StoryboardGenerator({
  aiShotCount,
  aiTargetDuration,
  dialogueMode,
  generatingStoryboard,
  llmConfigured,
  onAiShotCountChange,
  onAiTargetDurationChange,
  onDialogueModeChange,
  onGenerateStoryboard,
  onStoryIdeaChange,
  onStoryPlanModeChange,
  storyIdea,
  storyPlanMode,
}) {
  return (
    <div className="rounded-xl border border-indigo-500/30 bg-indigo-500/5 p-3 space-y-2.5">
      <div className="flex items-center justify-between gap-2">
        <span className="inline-flex items-center gap-1.5 text-xs font-semibold text-indigo-200">
          <Sparkles className="w-3.5 h-3.5 text-indigo-400" />
          <span>AI 创意重写 / 生成全部分镜</span>
        </span>
        <span
          className={`text-[10px] px-1.5 py-0.5 rounded border ${
            llmConfigured
              ? 'text-emerald-300 border-emerald-500/30 bg-emerald-500/10'
              : 'text-amber-300 border-amber-500/30 bg-amber-500/10'
          }`}
        >
          {llmConfigured ? 'DeepSeek 就绪' : '未配 Key'}
        </span>
      </div>

      <AutoGrowTextarea
        minHeight={64}
        value={storyIdea}
        onChange={(e) => onStoryIdeaChange(e.target.value)}
        placeholder="输入新故事创意，AI 将生成标题、画风前缀、各镜提示词与旁白…"
        className="w-full rounded-lg border border-slate-700/80 bg-[#0c121e] px-2.5 py-2 text-xs leading-relaxed text-slate-100 placeholder:text-slate-600 focus:outline-none focus:border-indigo-500"
      />

      <div className="flex flex-wrap gap-1.5">
        {IDEA_SUGGESTIONS.map((idea, idx) => (
          <button
            key={idx}
            type="button"
            onClick={() => onStoryIdeaChange(idea)}
            title={idea}
            className="max-w-full truncate rounded-full border border-slate-700/80 bg-slate-900/80 hover:border-indigo-400/60 hover:text-indigo-200 px-2 py-0.5 text-[11px] text-slate-400 transition-colors cursor-pointer"
          >
            {idea}
          </button>
        ))}
      </div>

      {onDialogueModeChange ? (
        <div className="space-y-1">
          <div className="flex items-center justify-between">
            <span className="text-[11px] font-medium text-slate-300">人声与台词编排</span>
            <span className="text-[10px] text-slate-500">
              {dialogueMode === 'narration' ? 'TTS 画外音' : 'H3 原声克隆对口型'}
            </span>
          </div>
          <SegmentedControl
            fullWidth
            size="xs"
            variant="subtle"
            value={dialogueMode}
            onChange={onDialogueModeChange}
            options={DIALOGUE_MODES}
          />
        </div>
      ) : null}

      <StoryScopeControl
        planMode={storyPlanMode}
        onPlanModeChange={onStoryPlanModeChange}
        targetDuration={aiTargetDuration}
        onTargetDurationChange={onAiTargetDurationChange}
        shotCount={aiShotCount}
        onShotCountChange={onAiShotCountChange}
        compact
      />

      <button
        type="button"
        disabled={generatingStoryboard || !llmConfigured || !storyIdea.trim()}
        onClick={onGenerateStoryboard}
        className="w-full inline-flex items-center justify-center gap-1.5 rounded-lg bg-gradient-to-r from-indigo-500 to-violet-500 hover:from-indigo-400 hover:to-violet-400 disabled:opacity-45 disabled:cursor-not-allowed px-3 py-2 text-xs font-semibold text-white shadow-sm shadow-indigo-500/20 transition-all cursor-pointer"
      >
        {generatingStoryboard ? (
          <>
            <Loader2 className="w-3.5 h-3.5 animate-spin" />
            <span>正在编排剧本…</span>
          </>
        ) : (
          <>
            <Sparkles className="w-3.5 h-3.5" />
            <span>AI 一键生成 / 替换分镜</span>
          </>
        )}
      </button>
    </div>
  );
}
