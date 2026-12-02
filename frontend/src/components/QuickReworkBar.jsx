import { useState } from 'react';
import { Clapperboard, PenLine } from 'lucide-react';

// 单镜底部快捷中文返工条：把一句批注交给导演 Agent（自动带上 focus_shot_index）
export default function QuickReworkBar({ shotIndex, onSend, disabled = false }) {
  const [text, setText] = useState('');

  const submit = (autoRender) => {
    const clean = text.trim();
    if (!clean || disabled) return;
    onSend?.(clean, shotIndex, autoRender);
    setText('');
  };

  return (
    <div className="mt-1 flex items-center gap-1.5 rounded-xl border border-violet-500/25 bg-violet-950/15 px-2 py-1.5 focus-within:border-violet-400/60">
      <input
        type="text"
        value={text}
        disabled={disabled}
        onChange={(e) => setText(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === 'Enter' && !e.nativeEvent.isComposing) submit(false);
        }}
        placeholder="✨ 对本镜提修改意见（例：台词没说完加到6秒 / 让他拍桌子 / 叠清脆铃声）"
        className="flex-1 min-w-0 bg-transparent text-[12px] text-slate-100 placeholder:text-slate-500 focus:outline-none"
      />
      <button
        type="button"
        disabled={disabled || !text.trim()}
        onClick={() => submit(false)}
        title="交给导演助手只改本镜剧本 / 音效，不跑显卡"
        className="inline-flex items-center gap-1 rounded-lg border border-slate-700 bg-[#111827] hover:bg-slate-800 disabled:opacity-40 px-2 py-1 text-[11px] text-slate-200 cursor-pointer shrink-0"
      >
        <PenLine className="w-3 h-3" />
        <span>仅改本镜</span>
      </button>
      <button
        type="button"
        disabled={disabled || !text.trim()}
        onClick={() => submit(true)}
        title="改完本镜后直接重拍（显卡在线时零弹窗；需唤醒云端时会弹确认卡）"
        className="inline-flex items-center gap-1 rounded-lg bg-violet-600 hover:bg-violet-500 disabled:opacity-40 px-2 py-1 text-[11px] font-semibold text-white cursor-pointer shrink-0"
      >
        <Clapperboard className="w-3 h-3" />
        <span>改戏并重拍</span>
      </button>
    </div>
  );
}
