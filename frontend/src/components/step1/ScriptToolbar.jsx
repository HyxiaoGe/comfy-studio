// 右侧顶栏：视图切换、旁白风格、AI 重写旁白、新增镜、下一步
import { ArrowRight, FileText, LayoutList, Loader2, Plus, Wand2 } from 'lucide-react';
import { NARRATION_STYLES } from '../../data/presets';
import SegmentedControl from '../ui/SegmentedControl';
import SelectDropdown from '../ui/SelectDropdown';

export default function ScriptToolbar({
  generatingNarration,
  isOutline,
  llmConfigured,
  manualViewRef,
  mode,
  narrationStyle,
  onAddShot,
  onGenerateNarration,
  onNarrationStyleChange,
  onNextStep,
  safeIndex,
  setActiveIndex,
  setViewMode,
  shots,
  viewMode,
}) {
  return (
    <div className="rounded-2xl border border-slate-800/90 bg-[#111827]/95 backdrop-blur-xl px-4 py-3 space-y-2.5 shadow-xl shadow-black/40 shrink-0">
      <div className="flex items-center justify-between gap-3 flex-wrap">
        <div className="flex items-center gap-3 flex-wrap">
          <div>
            <h2 className="text-sm font-bold text-slate-100">
              分镜文字脚本（共 {shots.length} 镜）
            </h2>
            <p className="text-[11px] text-slate-400 mt-0.5">
              {isOutline
                ? '旁白全文视图 · 在一个文本框里完整通读与微调故事旁白'
                : `逐镜详情分页 · 第 ${safeIndex + 1} / ${shots.length} 镜，支持左右滑动切换`}
            </p>
          </div>
          <SegmentedControl
            size="xs"
            variant="subtle"
            value={viewMode}
            onChange={(v) => {
              manualViewRef.current = true;
              setViewMode(v);
            }}
            options={[
              { value: 'outline', label: '旁白全文', icon: FileText },
              { value: 'detail', label: '逐镜详情', icon: LayoutList },
            ]}
          />
        </div>

        <div className="flex items-center gap-2 flex-wrap">
          <SelectDropdown
            size="sm"
            className="w-[116px]"
            value={narrationStyle}
            onChange={onNarrationStyleChange}
            options={NARRATION_STYLES}
          />
          <button
            type="button"
            onClick={onGenerateNarration}
            disabled={generatingNarration || !llmConfigured || shots.length === 0}
            className="inline-flex items-center gap-1.5 rounded-lg border border-indigo-500/40 bg-indigo-500/15 hover:bg-indigo-500/25 disabled:opacity-45 px-2.5 py-1.5 text-xs font-semibold text-indigo-200 transition-colors cursor-pointer"
          >
            {generatingNarration ? (
              <Loader2 className="w-3.5 h-3.5 animate-spin" />
            ) : (
              <Wand2 className="w-3.5 h-3.5" />
            )}
            <span>{generatingNarration ? '重写中…' : 'AI 重写旁白'}</span>
          </button>
          <button
            type="button"
            onClick={() => {
              onAddShot();
              setActiveIndex(shots.length);
            }}
            className="inline-flex items-center gap-1 rounded-lg border border-slate-700/80 bg-[#0c121e] hover:bg-slate-800 px-2.5 py-1.5 text-xs font-medium text-slate-200 transition-colors cursor-pointer"
          >
            <Plus className="w-3.5 h-3.5 text-blue-400" />
            <span>新增镜</span>
          </button>
          <button
            type="button"
            onClick={onNextStep}
            disabled={shots.length === 0}
            className="inline-flex items-center gap-1.5 rounded-xl bg-blue-600 hover:bg-blue-500 disabled:opacity-45 px-3.5 py-1.5 text-xs font-semibold text-white shadow-md shadow-blue-950/50 transition-colors cursor-pointer"
          >
            <span>{mode === 'video' ? '下一步：配音与视频' : '下一步：配音与生图'}</span>
            <ArrowRight className="w-3.5 h-3.5" />
          </button>
        </div>
      </div>
    </div>
  );
}
