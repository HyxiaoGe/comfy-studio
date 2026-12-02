import { useCallback, useEffect, useRef, useState } from 'react';
import {
  Bot,
  CheckCircle2,
  Clapperboard,
  Eraser,
  Loader2,
  PanelRightClose,
  PanelRightOpen,
  Send,
  Sparkles,
  XCircle,
} from 'lucide-react';
import { useToast } from './ui/ToastProvider';

const SUGGESTIONS = [
  '第 1 镜台词没说完，加到 6 秒',
  '给第 3 镜叠一下清脆的铜铃声',
  '把第 2 镜改成老白拍一下桌子',
  '全片重拍',
  '合成最终成片',
];

function parseSseChunk(block) {
  let event = 'message';
  const dataLines = [];
  block.split('\n').forEach((line) => {
    if (line.startsWith('event:')) event = line.slice(6).trim();
    else if (line.startsWith('data:')) dataLines.push(line.slice(5).trimStart());
  });
  if (!dataLines.length) return null;
  try {
    return { event, data: JSON.parse(dataLines.join('\n')) };
  } catch {
    return null;
  }
}

function ConfirmCard({ msg, onConfirm, busy }) {
  const act = msg.meta?.pending_action || {};
  const confirmed = Boolean(msg.meta?.confirmed);
  const nos = (act.shot_indices || []).map((i) => `#${String(i).padStart(2, '0')}`).join('、');
  return (
    <div className="rounded-xl border border-amber-500/40 bg-amber-500/10 p-3 space-y-2">
      <div className="flex items-center gap-1.5 text-xs font-bold text-amber-100">
        <Clapperboard className="w-3.5 h-3.5 text-amber-300" />
        <span>{act.type === 'confirm_wake' ? '唤醒云端 4090 确认' : '一键开拍确认卡'}</span>
      </div>
      <p className="text-[12px] text-slate-200 leading-relaxed">{act.summary}</p>
      <div className="grid grid-cols-2 gap-x-3 gap-y-1 text-[11px] text-slate-300">
        {nos ? (
          <span className="col-span-2">
            涉及镜号：<span className="text-amber-100 font-mono">{nos}</span>
          </span>
        ) : null}
        <span>目标显卡：{act.target_gpu === 'autodl' ? '云端 RTX 4090' : '本地 RTX 3060'}</span>
        <span>{act.need_wake_cloud ? '需开机唤醒' : '显卡在线'}</span>
        <span>预估耗时：约 {act.est_minutes} 分钟</span>
        <span>预估费用：¥{Number(act.est_cost_rmb || 0).toFixed(2)}</span>
      </div>
      {confirmed ? (
        <div className="inline-flex items-center gap-1 text-[11px] text-emerald-300">
          <CheckCircle2 className="w-3.5 h-3.5" />
          <span>已确认开拍</span>
        </div>
      ) : (
        <button
          type="button"
          disabled={busy}
          onClick={() => onConfirm(msg)}
          className="w-full inline-flex items-center justify-center gap-1.5 rounded-lg bg-amber-500 hover:bg-amber-400 disabled:opacity-50 px-3 py-1.5 text-xs font-bold text-slate-950 cursor-pointer"
        >
          {busy ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Clapperboard className="w-3.5 h-3.5" />}
          <span>🎬 确认开拍</span>
        </button>
      )}
      {msg.meta?.confirm_error ? <p className="text-[11px] text-rose-300">{msg.meta.confirm_error}</p> : null}
    </div>
  );
}

export default function DirectorSidebar({
  projectId,
  open,
  onOpenChange,
  request,
  onRequestConsumed,
  onBeforeSend,
  onProjectUpdated,
  onJobStarted,
  onComposeStarted,
}) {
  const { pushToast } = useToast();
  const [messages, setMessages] = useState([]);
  const [liveTools, setLiveTools] = useState([]);
  const [input, setInput] = useState('');
  const [streaming, setStreaming] = useState(false);
  const [confirming, setConfirming] = useState('');
  const [available, setAvailable] = useState(true);
  const listRef = useRef(null);
  const updatedRef = useRef(false);

  const loadMessages = useCallback(async () => {
    if (!projectId) {
      setMessages([]);
      return;
    }
    try {
      const r = await fetch(`/api/agent/messages?project_id=${encodeURIComponent(projectId)}`);
      const d = await r.json();
      if (r.ok) {
        setMessages(d.messages || []);
        setAvailable(d.available !== false);
      }
    } catch {
      // ignore
    }
  }, [projectId]);

  useEffect(() => {
    loadMessages();
  }, [loadMessages]);

  useEffect(() => {
    const el = listRef.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, [messages, liveTools, open]);

  const send = useCallback(
    async (text, { focusShotIndex = null, autoRenderSingle = false } = {}) => {
      const clean = (text || '').trim();
      if (!clean || !projectId || streaming) return;
      setStreaming(true);
      setInput('');
      updatedRef.current = false;
      const prefix = focusShotIndex ? `【#${String(focusShotIndex).padStart(2, '0')}】` : '';
      setMessages((prev) => [
        ...prev,
        { id: `local_${Date.now()}`, role: 'user', content: `${prefix}${clean}`, meta: {} },
      ]);
      try {
        await onBeforeSend?.();
        const r = await fetch('/api/agent/chat', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            project_id: projectId,
            message: clean,
            focus_shot_index: focusShotIndex,
            auto_render_single: autoRenderSingle,
          }),
        });
        if (!r.ok || !r.body) {
          const d = await r.json().catch(() => ({}));
          throw new Error(d.error || `HTTP ${r.status}`);
        }
        const reader = r.body.getReader();
        const decoder = new TextDecoder();
        let buf = '';
        for (;;) {
          const { value, done } = await reader.read();
          if (done) break;
          buf += decoder.decode(value, { stream: true });
          let cut;
          while ((cut = buf.indexOf('\n\n')) >= 0) {
            const block = buf.slice(0, cut);
            buf = buf.slice(cut + 2);
            const ev = parseSseChunk(block);
            if (!ev) continue;
            const { event, data } = ev;
            if (event === 'tool_start') {
              setLiveTools((prev) => [...prev, { tool: data.tool, label: data.label }]);
            } else if (event === 'tool_done') {
              setLiveTools((prev) => prev.slice(1));
              if (data.message) setMessages((prev) => [...prev, data.message]);
              if (data.project_updated) updatedRef.current = true;
              if (data.job_id) onJobStarted?.(data.job_id, data.shot_uids || []);
              if (data.compose_id) onComposeStarted?.(data.compose_id);
            } else if (event === 'assistant_message') {
              if (data.message) setMessages((prev) => [...prev, data.message]);
            } else if (event === 'error') {
              pushToast(`导演助手出错：${data.error}`, 'error');
            }
          }
        }
      } catch (e) {
        pushToast(`导演助手请求失败：${e.message}`, 'error');
      } finally {
        setLiveTools([]);
        setStreaming(false);
        if (updatedRef.current) onProjectUpdated?.();
        loadMessages();
      }
    },
    [projectId, streaming, onBeforeSend, onJobStarted, onComposeStarted, onProjectUpdated, pushToast, loadMessages]
  );

  useEffect(() => {
    if (!request || streaming) return;
    onRequestConsumed?.();
    send(request.text, { focusShotIndex: request.focusShotIndex, autoRenderSingle: request.autoRenderSingle });
  }, [request, streaming]); // eslint-disable-line react-hooks/exhaustive-deps

  const handleConfirm = async (msg) => {
    const act = msg.meta?.pending_action;
    if (!act) return;
    setConfirming(msg.id);
    try {
      const r = await fetch('/api/agent/confirm-action', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ project_id: projectId, action_id: act.id }),
      });
      const d = await r.json();
      if (!r.ok) throw new Error(d.error || `HTTP ${r.status}`);
      if (d.job_id) {
        onJobStarted?.(d.job_id, d.shot_uids || []);
        pushToast('已确认开拍，任务已提交显卡队列', 'success');
      } else {
        pushToast('已开始唤醒云端 4090', 'info');
      }
      await loadMessages();
    } catch (e) {
      pushToast(`开拍失败：${e.message}`, 'error');
      loadMessages();
    } finally {
      setConfirming('');
    }
  };

  const handleClear = async () => {
    if (!projectId || !window.confirm('清空本项目的导演对话记录？')) return;
    await fetch(`/api/agent/messages?project_id=${encodeURIComponent(projectId)}`, { method: 'DELETE' });
    setMessages([]);
  };

  if (!open) {
    return (
      <button
        type="button"
        onClick={() => onOpenChange?.(true)}
        title="展开导演助手"
        className="fixed right-0 top-1/2 -translate-y-1/2 z-30 inline-flex flex-col items-center gap-1 rounded-l-xl border border-r-0 border-violet-500/40 bg-[#0d1320] hover:bg-violet-500/15 px-2 py-3 text-[11px] text-violet-200 shadow-xl shadow-black/50 cursor-pointer"
      >
        <PanelRightOpen className="w-4 h-4" />
        <span className="[writing-mode:vertical-rl] tracking-widest">导演助手</span>
      </button>
    );
  }

  return (
    <>
      <div className="lg:hidden fixed inset-0 z-40 bg-black/60" onClick={() => onOpenChange?.(false)} />
      <aside className="fixed right-0 top-14 bottom-0 z-40 lg:z-30 w-[min(92vw,380px)] flex flex-col border-l border-slate-800 bg-[#0d1320] shadow-2xl shadow-black/50">
        <div className="flex items-center justify-between gap-2 px-3.5 py-2.5 border-b border-slate-800">
          <div className="flex items-center gap-1.5">
            <Bot className="w-4 h-4 text-violet-300" />
            <span className="text-xs font-bold text-slate-100">🎬 导演助手 Agent</span>
            {!available ? (
              <span className="rounded border border-amber-500/30 bg-amber-500/10 px-1 text-[10px] text-amber-200">未配 Key</span>
            ) : null}
          </div>
          <div className="flex items-center gap-1">
            <button
              type="button"
              onClick={handleClear}
              title="清空对话"
              className="rounded-lg p-1.5 text-slate-500 hover:text-slate-200 hover:bg-slate-800 cursor-pointer"
            >
              <Eraser className="w-3.5 h-3.5" />
            </button>
            <button
              type="button"
              onClick={() => onOpenChange?.(false)}
              title="收起"
              className="rounded-lg p-1.5 text-slate-500 hover:text-slate-200 hover:bg-slate-800 cursor-pointer"
            >
              <PanelRightClose className="w-3.5 h-3.5" />
            </button>
          </div>
        </div>

        <div ref={listRef} className="flex-1 overflow-y-auto px-3.5 py-3 space-y-2.5">
          {messages.length === 0 && !streaming ? (
            <div className="space-y-2 pt-2">
              <p className="text-[12px] text-slate-400 leading-relaxed">
                用中文说审片意见就行：改台词、加秒数、换动作、叠音效、重拍、合成成片、开关云端 4090。
                批量重拍或需要唤醒云端时，会先弹一张开拍确认卡。
              </p>
              <div className="flex flex-wrap gap-1.5">
                {SUGGESTIONS.map((sg) => (
                  <button
                    key={sg}
                    type="button"
                    onClick={() => send(sg)}
                    disabled={!available}
                    className="inline-flex items-center gap-1 rounded-full border border-violet-500/30 bg-violet-500/10 hover:bg-violet-500/20 disabled:opacity-40 px-2.5 py-1 text-[11px] text-violet-100 cursor-pointer"
                  >
                    <Sparkles className="w-3 h-3" />
                    <span>{sg}</span>
                  </button>
                ))}
              </div>
            </div>
          ) : null}

          {messages.map((m) => {
            if (m.role === 'user') {
              return (
                <div key={m.id} className="flex justify-end">
                  <div className="max-w-[85%] rounded-2xl rounded-br-sm bg-blue-600/90 px-3 py-2 text-[12.5px] text-white leading-relaxed whitespace-pre-wrap">
                    {m.content}
                  </div>
                </div>
              );
            }
            if (m.role === 'tool_summary') {
              if (m.meta?.pending_action) {
                return <ConfirmCard key={m.id} msg={m} onConfirm={handleConfirm} busy={confirming === m.id} />;
              }
              const ok = m.meta?.ok !== false;
              return (
                <div key={m.id} className="flex">
                  <span
                    className={`inline-flex items-center gap-1 rounded-full border px-2.5 py-1 text-[11px] ${
                      ok
                        ? 'border-emerald-500/30 bg-emerald-500/10 text-emerald-200'
                        : 'border-rose-500/30 bg-rose-500/10 text-rose-200'
                    }`}
                  >
                    {ok ? null : <XCircle className="w-3 h-3" />}
                    <span>{m.content}</span>
                  </span>
                </div>
              );
            }
            return (
              <div key={m.id} className="flex">
                <div
                  className={`max-w-[90%] rounded-2xl rounded-bl-sm border px-3 py-2 text-[12.5px] leading-relaxed whitespace-pre-wrap ${
                    m.meta?.error
                      ? 'border-rose-500/30 bg-rose-500/10 text-rose-100'
                      : 'border-slate-800 bg-[#111827] text-slate-100'
                  }`}
                >
                  {m.content}
                </div>
              </div>
            );
          })}

          {liveTools.map((t, i) => (
            <div key={`live_${i}`} className="flex">
              <span className="inline-flex items-center gap-1 rounded-full border border-blue-500/30 bg-blue-500/10 px-2.5 py-1 text-[11px] text-blue-200">
                <Loader2 className="w-3 h-3 animate-spin" />
                <span>{t.label}</span>
              </span>
            </div>
          ))}
          {streaming && liveTools.length === 0 ? (
            <div className="inline-flex items-center gap-1.5 text-[11px] text-slate-400">
              <Loader2 className="w-3 h-3 animate-spin" />
              <span>导演助手思考中…</span>
            </div>
          ) : null}
        </div>

        <div className="border-t border-slate-800 p-3">
          <div className="flex items-end gap-2 rounded-xl border border-slate-700 focus-within:border-violet-400 bg-[#090d14] px-2.5 py-2">
            <textarea
              rows={2}
              value={input}
              disabled={!projectId || !available}
              onChange={(e) => setInput(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) {
                  e.preventDefault();
                  send(input);
                }
              }}
              placeholder={available ? '说说你的审片意见…（回车发送，Shift+回车换行）' : '请先在 .env 配置 DEEPSEEK_API_KEY'}
              className="flex-1 resize-none bg-transparent text-[12.5px] text-slate-100 placeholder:text-slate-600 focus:outline-none"
            />
            <button
              type="button"
              disabled={streaming || !input.trim() || !available}
              onClick={() => send(input)}
              className="rounded-lg bg-violet-600 hover:bg-violet-500 disabled:opacity-40 p-2 text-white cursor-pointer"
            >
              {streaming ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Send className="w-3.5 h-3.5" />}
            </button>
          </div>
        </div>
      </aside>
    </>
  );
}
