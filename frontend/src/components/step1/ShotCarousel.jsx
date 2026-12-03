// 逐镜详情视图：滑动 / 键盘切换的单镜卡与分页圆点
import { ChevronLeft, ChevronRight } from 'lucide-react';
import ScriptShotCard from './ScriptShotCard';

export default function ShotCarousel({
  activeShot,
  compilingUids,
  dialogueMode,
  dragOffset,
  handleSlidePointerDown,
  handleSlidePointerEnd,
  handleSlidePointerMove,
  handleSlideWheel,
  llmConfigured,
  mode,
  onChangeShotDialogue,
  onChangeShotDuration,
  onChangeShotMotion,
  onChangeShotNarration,
  onChangeShotPrompt,
  onChangeShotSceneZh,
  onChangeShotVideoPrompt,
  onCompileShot,
  onDeleteShot,
  onDuplicateShot,
  onMoveShotDown,
  onMoveShotUp,
  refImages,
  renderShotFooter,
  safeIndex,
  setActiveIndex,
  shots,
}) {
  return (
    <div className="flex-1 flex flex-col rounded-2xl border border-slate-800/90 bg-[#111827]/95 p-4 justify-between gap-3 shadow-xl shadow-black/30">
      {/* Swipeable Card Viewport */}
      <div
        onPointerDown={handleSlidePointerDown}
        onPointerMove={handleSlidePointerMove}
        onPointerUp={handleSlidePointerEnd}
        onPointerCancel={handleSlidePointerEnd}
        onWheel={handleSlideWheel}
        className="flex-1 flex flex-col overflow-hidden touch-pan-y select-none cursor-grab active:cursor-grabbing"
      >
        {activeShot ? (
          <div
            className="flex-1 flex flex-col transition-transform duration-150 ease-out select-text"
            style={{ transform: `translateX(${dragOffset}px)` }}
          >
            <ScriptShotCard
              key={activeShot.uid}
              shot={activeShot}
              index={safeIndex}
              total={shots.length}
              isVideoMode={mode === 'video'}
              dialogueMode={dialogueMode}
              refImages={refImages}
              onChangeDialogue={(val) => onChangeShotDialogue?.(activeShot.uid, val)}
              onChangeNarration={(val) => onChangeShotNarration(activeShot.uid, val)}
              onChangePrompt={(val) => onChangeShotPrompt(activeShot.uid, val)}
              onChangeVideoPrompt={(val) => onChangeShotVideoPrompt?.(activeShot.uid, val)}
              onChangeSceneZh={(val) => onChangeShotSceneZh?.(activeShot.uid, val)}
              onChangeDuration={(val) => onChangeShotDuration?.(activeShot.uid, val)}
              onChangeMotion={(val) => onChangeShotMotion?.(activeShot.uid, val)}
              onRecompile={onCompileShot ? () => onCompileShot(activeShot.uid, 'compile') : null}
              onExtractZh={onCompileShot ? () => onCompileShot(activeShot.uid, 'extract_zh') : null}
              compiling={compilingUids.includes(activeShot.uid)}
              llmConfigured={llmConfigured}
              footer={renderShotFooter ? renderShotFooter(activeShot, safeIndex) : null}
              onMoveUp={() => {
                if (safeIndex > 0) {
                  onMoveShotUp(safeIndex);
                  setActiveIndex(safeIndex - 1);
                }
              }}
              onMoveDown={() => {
                if (safeIndex < shots.length - 1) {
                  onMoveShotDown(safeIndex);
                  setActiveIndex(safeIndex + 1);
                }
              }}
              onDuplicate={() => {
                onDuplicateShot(safeIndex);
                setActiveIndex(safeIndex + 1);
              }}
              onDelete={() => {
                onDeleteShot(activeShot.uid);
                setActiveIndex((i) => Math.max(0, Math.min(i, shots.length - 2)));
              }}
            />
          </div>
        ) : (
          <div className="flex-1 flex items-center justify-center text-xs text-slate-500">
            暂无分镜，请点击上方「新增镜」
          </div>
        )}
      </div>

      {/* Bottom Carousel Pagination Dots & Arrows */}
      {shots.length > 0 ? (
        <div className="pt-2.5 border-t border-slate-800/80 flex items-center justify-between gap-3 flex-wrap shrink-0">
          <button
            type="button"
            onClick={() => setActiveIndex((safeIndex - 1 + shots.length) % shots.length)}
            disabled={shots.length <= 1}
            title={safeIndex === 0 ? '循环到最后一镜' : '上一镜'}
            className="inline-flex items-center gap-1 rounded-lg border border-slate-700/80 bg-[#0c121e] hover:bg-slate-800 disabled:opacity-35 disabled:cursor-not-allowed px-2.5 py-1.5 text-xs font-medium text-slate-200 cursor-pointer transition-colors"
          >
            <ChevronLeft className="w-3.5 h-3.5" />
            <span>{safeIndex === 0 && shots.length > 1 ? '末镜' : '上一镜'}</span>
          </button>

          <div className="flex flex-col items-center gap-1.5 flex-1 min-w-0">
            <div className="flex items-center justify-center gap-1.5 flex-wrap max-w-full">
              {shots.map((s, idx) => {
                const active = idx === safeIndex;
                return (
                  <button
                    key={s.uid}
                    type="button"
                    onClick={() => setActiveIndex(idx)}
                    title={`第 ${idx + 1} 镜${s.narration ? `：${s.narration.slice(0, 18)}` : ''}`}
                    aria-label={`切换到第 ${idx + 1} 镜`}
                    className={`rounded-full transition-all cursor-pointer ${
                      active
                        ? 'w-7 h-2.5 bg-blue-500 shadow-[0_0_8px_rgba(59,130,246,0.7)]'
                        : 'w-2.5 h-2.5 bg-slate-700 hover:bg-slate-500'
                    }`}
                  />
                );
              })}
            </div>
            <span className="text-[10px] text-slate-500 tabular-nums">
              第 {safeIndex + 1} / {shots.length} 镜 · 支持鼠标拖拽 / 触屏 / 触摸板左右滑动切换
            </span>
          </div>

          <button
            type="button"
            onClick={() => setActiveIndex((safeIndex + 1) % shots.length)}
            disabled={shots.length <= 1}
            title={safeIndex === shots.length - 1 ? '回到第一镜' : '下一镜'}
            className="inline-flex items-center gap-1 rounded-lg border border-slate-700/80 bg-[#0c121e] hover:bg-slate-800 disabled:opacity-35 disabled:cursor-not-allowed px-2.5 py-1.5 text-xs font-medium text-slate-200 cursor-pointer transition-colors"
          >
            <span>{safeIndex === shots.length - 1 && shots.length > 1 ? '回首镜' : '下一镜'}</span>
            <ChevronRight className="w-3.5 h-3.5" />
          </button>
        </div>
      ) : null}
    </div>
  );
}
