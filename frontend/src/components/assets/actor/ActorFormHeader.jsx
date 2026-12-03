// 表单顶栏：返回演员库、上一个 / 下一个演员、素材来源页签
import { Film, Upload, Wand2 } from 'lucide-react';

export default function ActorFormHeader({
  aiAvailable,
  form,
  goTo,
  handleBack,
  nav,
  nonAi,
  setSource,
  showMedia,
  source,
}) {
  return (
    <div className="flex items-center justify-between gap-2">
      <div className="flex items-center gap-2">
        <button
          type="button"
          onClick={handleBack}
          className="rounded-lg border border-slate-700 bg-[#111827] hover:bg-slate-800 px-2 py-1 text-[11px] text-slate-300 cursor-pointer"
        >
          ← 返回演员库
        </button>
        <span className="text-xs font-semibold text-slate-100">{form.id ? `编辑：${form.name || '演员'}` : '新建演员'}</span>
        {nav && nav.total > 1 ? (
          <div className="flex items-center gap-1 text-[11px] text-slate-400">
            <button
              type="button"
              title="上一个演员（←）"
              onClick={() => goTo(nav.onPrev)}
              className="rounded-md border border-slate-700 bg-[#111827] hover:bg-slate-800 px-1.5 py-0.5 text-slate-200 cursor-pointer"
            >
              ‹
            </button>
            <span className="tabular-nums">
              {nav.index + 1}/{nav.total}
            </span>
            <button
              type="button"
              title="下一个演员（→）"
              onClick={() => goTo(nav.onNext)}
              className="rounded-md border border-slate-700 bg-[#111827] hover:bg-slate-800 px-1.5 py-0.5 text-slate-200 cursor-pointer"
            >
              ›
            </button>
          </div>
        ) : null}
      </div>
      {showMedia ? (
      <div className="flex items-center gap-2">
        <span className="text-[10.5px] text-slate-500">素材来源</span>
        <div role="tablist" className="flex items-center gap-3 border-b border-slate-800">
        {[
          ...(aiAvailable && !nonAi ? [{ v: 'ai', label: 'AI 生成（推荐）', Icon: Wand2 }] : []),
          { v: 'video', label: '从影视片段提取', Icon: Film },
          { v: 'upload', label: '上传图片 + 音频', Icon: Upload },
        ].map(({ v, label, Icon }) => (
          <button
            key={v}
            type="button"
            role="tab"
            aria-selected={source === v}
            onClick={() => setSource(v)}
            className={`-mb-px inline-flex items-center gap-1 border-b-2 px-0.5 pb-1 text-[11px] cursor-pointer ${
              source === v
                ? 'border-blue-400 text-blue-200'
                : 'border-transparent text-slate-500 hover:text-slate-300'
            }`}
          >
            <Icon className="w-3 h-3" />
            <span>{label}</span>
          </button>
        ))}
        </div>
      </div>
      ) : null}
    </div>
  );
}
