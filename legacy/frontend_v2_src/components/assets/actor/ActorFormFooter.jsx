// 底部按钮：更换素材、取消、保存入库
import { Check, Loader2 } from 'lucide-react';

export default function ActorFormFooter({
  busy,
  handleBack,
  handleSave,
  nonAi,
  setShowMedia,
  showMedia,
}) {
  return (
    <div className="flex items-center justify-end gap-2">
      {nonAi && !showMedia ? (
        <button
          type="button"
          onClick={() => setShowMedia(true)}
          className="mr-auto text-[11px] text-slate-500 hover:text-slate-300 cursor-pointer"
        >
          更换定妆照或原声
        </button>
      ) : null}
      <button
        type="button"
        onClick={handleBack}
        className="rounded-lg border border-slate-700 bg-[#111827] hover:bg-slate-800 px-3 py-1.5 text-xs text-slate-300 cursor-pointer"
      >
        取消
      </button>
      <button
        type="button"
        disabled={Boolean(busy)}
        onClick={handleSave}
        className="inline-flex items-center gap-1.5 rounded-lg bg-blue-600 hover:bg-blue-500 disabled:opacity-45 px-3 py-1.5 text-xs font-semibold text-white cursor-pointer"
      >
        {busy === 'save' ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Check className="w-3.5 h-3.5" />}
        <span>保存入库</span>
      </button>
    </div>
  );
}
