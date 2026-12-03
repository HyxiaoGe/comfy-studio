// 旁白全文视图：一个文本框通读与修改全部旁白
import { Check, Copy } from 'lucide-react';

export default function OutlineEditor({
  copiedOutline,
  handleCopyOutline,
  handleOutlineChange,
  outlineEditingRef,
  outlineLines,
  outlineText,
  setOutlineText,
  shots,
  totalChars,
}) {
  return (
    <div className="flex-1 flex flex-col rounded-2xl border border-slate-800/90 bg-[#111827]/95 p-4 gap-2.5 shadow-xl shadow-black/30">
      <div className="flex items-center justify-between gap-2 shrink-0">
        <span className="text-xs font-semibold text-indigo-300">
          完整旁白文稿（每行对应第 1～{shots.length} 镜）
        </span>
        <div className="flex items-center gap-2">
          <span className="text-[11px] text-slate-400 tabular-nums">
            {totalChars} 字 · {outlineLines.length} 行
          </span>
          {outlineText.trim() ? (
            <button
              type="button"
              onClick={handleCopyOutline}
              className="inline-flex items-center gap-1 rounded-md border border-slate-800 bg-[#0c121e] hover:bg-slate-800 px-2 py-1 text-[11px] text-slate-300 cursor-pointer transition-colors"
            >
              {copiedOutline ? (
                <>
                  <Check className="w-3 h-3 text-emerald-400" />
                  <span className="text-emerald-300">已复制</span>
                </>
              ) : (
                <>
                  <Copy className="w-3 h-3" />
                  <span>复制全文</span>
                </>
              )}
            </button>
          ) : null}
        </div>
      </div>

      <textarea
        value={outlineText}
        onFocus={() => {
          outlineEditingRef.current = true;
        }}
        onBlur={() => {
          outlineEditingRef.current = false;
          setOutlineText(
            shots.map((s) => (s.narration || '').replace(/\n+/g, ' ').trim()).join('\n')
          );
        }}
        onChange={(e) => handleOutlineChange(e.target.value)}
        placeholder="每行代表一个镜头的中文旁白，可直接完整阅读或修改…"
        className="flex-1 w-full min-h-[340px] rounded-xl border border-indigo-500/25 focus:border-indigo-400 bg-[#090d14]/90 px-4 py-3.5 text-[14px] leading-[1.95] text-slate-100 placeholder-slate-500 focus:outline-none resize-none"
      />

      <div className="flex items-center justify-between gap-2 text-[11px] text-slate-500 shrink-0 flex-wrap">
        <span>
          无需来回翻滚，直接通读整篇旁白；如需逐镜微调英文生图提示词，点上方「逐镜详情」。
        </span>
        {outlineLines.length !== shots.length ? (
          <span className="text-amber-300 font-medium tabular-nums">
            当前 {outlineLines.length} 行（分镜共 {shots.length} 镜，将按非空行顺序对齐）
          </span>
        ) : null}
      </div>
    </div>
  );
}
