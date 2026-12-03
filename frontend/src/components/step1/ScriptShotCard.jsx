// 逐镜详情视图里的单镜卡：镜号、景别标签、排序 / 复制 / 删除，以及中文分镜编辑器
import { ArrowDown, ArrowUp, Camera, Copy, Trash2 } from 'lucide-react';
import { CAMERA_FRAMING_RE, splitPromptTags } from '../ui/PromptTagsField';
import ShotZhEditor from '../ShotZhEditor';

export default function ScriptShotCard({
  shot,
  index,
  total,
  isVideoMode = false,
  dialogueMode = 'narration',
  refImages = [],
  onChangeDialogue,
  onChangeNarration,
  onChangePrompt,
  onChangeVideoPrompt,
  onChangeSceneZh,
  onChangeDuration,
  onChangeMotion,
  onRecompile,
  onExtractZh,
  compiling = false,
  llmConfigured = false,
  footer = null,
  onMoveUp,
  onMoveDown,
  onDuplicate,
  onDelete,
}) {
  const tags = splitPromptTags(shot.prompt);

  return (
    <article
      id={`script-shot-${index}`}
      className="h-full flex flex-col rounded-2xl border border-slate-800/90 hover:border-slate-700/80 bg-[#0d1320]/90 p-4 gap-3 transition-colors"
    >
      <div className="flex items-center justify-between gap-2 shrink-0">
        <div className="flex items-center gap-2">
          <span className="rounded-md bg-blue-500/15 border border-blue-500/30 px-2 py-0.5 text-xs font-mono font-bold text-blue-300">
            #{String(index + 1).padStart(2, '0')}
          </span>
          {tags.length > 0 && CAMERA_FRAMING_RE.test(tags[0]) ? (
            <span className="inline-flex items-center gap-1 rounded-md border border-cyan-500/30 bg-cyan-500/10 px-2 py-0.5 text-[11px] font-medium text-cyan-200">
              <Camera className="w-3 h-3 text-cyan-400" />
              <span>{tags[0]}</span>
            </span>
          ) : null}
        </div>

        <div className="flex items-center gap-1">
          <button
            type="button"
            onClick={onMoveUp}
            disabled={index === 0}
            title="上移"
            className="rounded-lg border border-slate-800 bg-[#0c121e] hover:bg-slate-800 disabled:opacity-35 p-1.5 text-slate-400 hover:text-slate-100 cursor-pointer"
          >
            <ArrowUp className="w-3.5 h-3.5" />
          </button>
          <button
            type="button"
            onClick={onMoveDown}
            disabled={index === total - 1}
            title="下移"
            className="rounded-lg border border-slate-800 bg-[#0c121e] hover:bg-slate-800 disabled:opacity-35 p-1.5 text-slate-400 hover:text-slate-100 cursor-pointer"
          >
            <ArrowDown className="w-3.5 h-3.5" />
          </button>
          <button
            type="button"
            onClick={onDuplicate}
            title="复制此镜"
            className="rounded-lg border border-slate-800 bg-[#0c121e] hover:bg-slate-800 p-1.5 text-slate-400 hover:text-slate-100 cursor-pointer"
          >
            <Copy className="w-3.5 h-3.5" />
          </button>
          <button
            type="button"
            onClick={onDelete}
            title="删除此镜"
            className="rounded-lg border border-slate-800 bg-[#0c121e] hover:bg-rose-500/15 hover:border-rose-500/40 p-1.5 text-slate-400 hover:text-rose-300 cursor-pointer"
          >
            <Trash2 className="w-3.5 h-3.5" />
          </button>
        </div>
      </div>

      <ShotZhEditor
        shot={shot}
        refImages={refImages}
        dialogueMode={dialogueMode}
        isVideoMode={isVideoMode}
        llmConfigured={llmConfigured}
        compiling={compiling}
        onChangeSceneZh={onChangeSceneZh}
        onChangeDialogue={onChangeDialogue}
        onChangeNarration={onChangeNarration}
        onChangeDuration={onChangeDuration}
        onChangeMotion={onChangeMotion}
        onChangePrompt={onChangePrompt}
        onChangeVideoPrompt={onChangeVideoPrompt}
        onRecompile={onRecompile}
        onExtractZh={onExtractZh}
      />
      {footer}
    </article>
  );
}
