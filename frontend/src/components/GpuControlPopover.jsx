import { useEffect, useRef, useState } from 'react';
import { Cloud, Cpu, Hourglass, KeyRound, Loader2, Power, Terminal, Timer, Zap } from 'lucide-react';
import { useToast } from './ui/ToastProvider';

function fmtCountdown(sec) {
  if (sec == null || !Number.isFinite(sec)) return '';
  const s = Math.max(0, Math.round(sec));
  const m = Math.floor(s / 60);
  return `${String(m).padStart(2, '0')}:${String(s % 60).padStart(2, '0')}`;
}

function shortGpuName(name, fallback) {
  const m = /(RTX\s*)?(\d{4})/i.exec(name || '');
  return m ? m[2] : fallback;
}

async function postGpu(action, body) {
  const r = await fetch(`/api/gpu/${action}`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body || {}),
  });
  const data = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(data.error || `HTTP ${r.status}`);
  return data;
}

export default function GpuControlPopover({ health, gpuProgress, onRefreshHealth }) {
  const { pushToast } = useToast();
  const [open, setOpen] = useState(false);
  const [status, setStatus] = useState(health?.gpu || null);
  const [remaining, setRemaining] = useState(null);
  const [busy, setBusy] = useState('');
  const [mode, setMode] = useState('manual_ssh');
  const [sshCmd, setSshCmd] = useState('');
  const [token, setToken] = useState('');
  const [uuid, setUuid] = useState('');
  const [localUrl, setLocalUrl] = useState('');
  const [idleMin, setIdleMin] = useState(15);
  const [autoOff, setAutoOff] = useState(true);
  const rootRef = useRef(null);
  const lastEventIdRef = useRef(null);
  const formInitRef = useRef(false);

  useEffect(() => {
    if (health?.gpu && !health._stale) setStatus(health.gpu);
  }, [health]);

  // /api/gpu/status 只要 1ms，刷新页面后先用它点亮胶囊，不必等较慢的 /api/health
  useEffect(() => {
    let alive = true;
    fetch('/api/gpu/status')
      .then((r) => (r.ok ? r.json() : null))
      .then((st) => {
        if (alive && st?.activeTarget) setStatus(st);
      })
      .catch(() => {});
    return () => {
      alive = false;
    };
  }, []);

  useEffect(() => {
    if (!status) return;
    setRemaining(status.idleRemainingSec);
    const evt = status.lastEvent;
    if (evt && lastEventIdRef.current !== null && evt.id !== lastEventIdRef.current) {
      pushToast(evt.text, evt.level === 'error' ? 'error' : evt.level === 'success' ? 'success' : 'info');
    }
    if (evt) lastEventIdRef.current = evt.id;
    else if (lastEventIdRef.current === null) lastEventIdRef.current = 0;
    if (!formInitRef.current && status.config) {
      formInitRef.current = true;
      const c = status.config;
      setMode(c.autodlMode || 'manual_ssh');
      setUuid(c.autodlProInstanceUuid || '');
      setLocalUrl(c.localComfyuiUrl || '');
      setIdleMin(Math.max(1, Math.round((c.idleTimeoutSec || 900) / 60)));
      setAutoOff(c.autoShutdownEnabled !== false);
      setToken(c.autodlApiToken || '');
    }
  }, [status, pushToast]);

  // 本地每秒递减倒计时，health 每 8 秒校准
  useEffect(() => {
    if (remaining == null) return undefined;
    const id = setInterval(() => setRemaining((r) => (r == null ? r : Math.max(0, r - 1))), 1000);
    return () => clearInterval(id);
  }, [remaining == null]); // eslint-disable-line react-hooks/exhaustive-deps

  // 唤醒中快速轮询
  useEffect(() => {
    if (status?.powerState !== 'booting' && status?.powerState !== 'stopping') return undefined;
    const id = setInterval(async () => {
      try {
        const r = await fetch('/api/gpu/status');
        if (r.ok) setStatus(await r.json());
      } catch {
        // ignore
      }
    }, 2000);
    return () => clearInterval(id);
  }, [status?.powerState]);

  useEffect(() => {
    if (!open) return undefined;
    const onDown = (e) => {
      if (rootRef.current && !rootRef.current.contains(e.target)) setOpen(false);
    };
    document.addEventListener('mousedown', onDown);
    return () => document.removeEventListener('mousedown', onDown);
  }, [open]);

  const run = async (key, fn) => {
    setBusy(key);
    try {
      const st = await fn();
      if (st && st.activeTarget) setStatus(st);
      onRefreshHealth?.();
      return st;
    } catch (e) {
      pushToast(e.message, 'error');
      return null;
    } finally {
      setBusy('');
    }
  };

  const saveConfig = () =>
    run('save', async () => {
      const body = {
        autodl_mode: mode,
        local_comfyui_url: localUrl.trim(),
        idle_timeout_sec: Math.max(60, Math.round(Number(idleMin) || 15) * 60),
        auto_shutdown_enabled: autoOff,
      };
      if (mode === 'manual_ssh' && sshCmd.trim()) body.ssh_command = sshCmd.trim();
      if (mode === 'pro_api') {
        body.autodl_pro_instance_uuid = uuid.trim();
        if (token.trim() && !token.startsWith('****')) body.autodl_api_token = token.trim();
      }
      const st = await postGpu('config', body);
      pushToast('算力配置已保存', 'success');
      return st;
    });

  const switchTo = (target) =>
    run(`switch_${target}`, async () => {
      if (target === 'autodl') await saveConfig();
      return postGpu('switch', { target });
    });

  const gpu = status || {};
  const onCloud = gpu.activeTarget === 'autodl' && gpu.powerState === 'online';
  const booting = gpu.powerState === 'booting';
  const cloudUp = gpu.powerState === 'online';
  const progressBusy = Boolean(gpuProgress?.busy);
  const pct = Number.isFinite(gpuProgress?.pct)
    ? Math.min(100, Math.round(gpuProgress.pct))
    : gpuProgress?.total > 0
    ? Math.min(100, Math.round((gpuProgress.done / gpuProgress.total) * 100))
    : 0;
  const stale = !health || Boolean(health._stale);
  const comfyOk = health?.comfyui === 'ok';
  const res = (gpu.h3Megapixels ?? health?.h3_megapixels ?? 0.4) >= 1 ? '768p' : '480p';

  const label = !health
    ? '检测服务中…'
    : booting
    ? '⏳ 正在唤醒云端 4090…'
    : onCloud
    ? `⚡ 云端 ${shortGpuName(gpu.gpuName, '4090')} · ${res}${
        gpu.autoShutdownEnabled === false ? ' · 不自动关机' : remaining != null ? ` · ${fmtCountdown(remaining)} 后关机` : ''
      }`
    : comfyOk
    ? `🏠 本地 ${shortGpuName(gpu.gpuName || health?.gpu_name, '3060')} · ${res}`
    : '🏠 本地 ComfyUI 离线';

  const dotCls = progressBusy
    ? 'bg-amber-400 shadow-[0_0_8px_rgba(251,191,36,0.75)] animate-pulse'
    : stale
    ? 'bg-slate-500 animate-pulse'
    : booting
    ? 'bg-sky-400 animate-pulse'
    : comfyOk
    ? 'bg-emerald-400 shadow-[0_0_8px_rgba(52,211,153,0.7)]'
    : 'bg-rose-400 shadow-[0_0_8px_rgba(251,113,133,0.65)]';

  const tooltip = health
    ? [
        progressBusy ? gpuProgress.text : '',
        `ComfyUI: ${health.comfyui === 'ok' ? '在线' : '离线'} (${health.comfyui_url || ''})`,
        `FFmpeg: ${health.ffmpeg ? (health.nvenc ? 'NVENC' : 'x264') : '缺失'}`,
        `DeepSeek: ${health.llm_configured ? '已配置' : '未配置'}`,
        `TTS: ${health.tts_configured ? health.tts_provider : '未配置'}`,
      ]
        .filter(Boolean)
        .join(' | ')
    : '';

  const inputCls =
    'w-full rounded-lg border border-slate-700/80 bg-[#090d14] px-2.5 py-1.5 text-[11px] text-slate-100 placeholder:text-slate-500 focus:outline-none focus:border-blue-500';

  return (
    <div ref={rootRef} className="relative">
      <button
        type="button"
        title={tooltip}
        onClick={() => setOpen((v) => !v)}
        className="relative overflow-hidden inline-flex items-center gap-2 rounded-lg border border-slate-800 hover:border-slate-600 bg-[#111827] px-3 py-1.5 text-xs text-slate-300 cursor-pointer transition-colors"
      >
        <span className={`w-2 h-2 rounded-full shrink-0 ${dotCls}`} />
        <span className="whitespace-nowrap tabular-nums">
          {label}
          {progressBusy ? ` · ${pct}%` : ''}
        </span>
        {progressBusy ? (
          <div
            className="absolute inset-x-0 bottom-0 h-[2px] bg-gradient-to-r from-blue-500 to-cyan-400 transition-all duration-300"
            style={{ width: `${pct}%` }}
          />
        ) : null}
      </button>

      {open ? (
        <div className="absolute right-0 mt-2 w-[360px] rounded-xl border border-slate-700 bg-[#0d1320] shadow-2xl shadow-black/60 p-3.5 space-y-3 z-50">
          <div className="flex items-center justify-between">
            <span className="text-xs font-bold text-slate-100">算力管理</span>
            <span className="text-[10px] text-slate-500 truncate max-w-[200px]" title={gpu.comfyuiUrl}>
              {gpu.comfyuiUrl}
            </span>
          </div>

          {progressBusy ? (
            <div className="rounded-lg border border-amber-500/30 bg-amber-500/10 px-2.5 py-1.5 text-[11px] text-amber-200">
              {gpuProgress.text} · {pct}%
            </div>
          ) : null}

          <div className="grid grid-cols-2 gap-2">
            <button
              type="button"
              disabled={Boolean(busy)}
              onClick={() => switchTo('local')}
              className={`inline-flex items-center justify-center gap-1.5 rounded-lg border px-2 py-2 text-xs font-semibold cursor-pointer disabled:opacity-50 ${
                !onCloud && !booting
                  ? 'border-emerald-500/60 bg-emerald-500/15 text-emerald-100'
                  : 'border-slate-700 bg-[#111827] text-slate-300 hover:bg-slate-800'
              }`}
            >
              <Cpu className="w-3.5 h-3.5" />
              <span>本地 3060</span>
            </button>
            <button
              type="button"
              disabled={Boolean(busy) || booting}
              onClick={() => switchTo('autodl')}
              className={`inline-flex items-center justify-center gap-1.5 rounded-lg border px-2 py-2 text-xs font-semibold cursor-pointer disabled:opacity-50 ${
                onCloud || booting
                  ? 'border-violet-400/60 bg-violet-500/15 text-violet-100'
                  : 'border-slate-700 bg-[#111827] text-slate-300 hover:bg-slate-800'
              }`}
            >
              {booting || busy === 'switch_autodl' ? (
                <Loader2 className="w-3.5 h-3.5 animate-spin" />
              ) : (
                <Zap className="w-3.5 h-3.5" />
              )}
              <span>{booting ? '唤醒中…' : cloudUp && !onCloud ? '切回云端 4090' : '云端 4090'}</span>
            </button>
          </div>

          {cloudUp ? (
            <div className="flex items-center gap-2 rounded-lg border border-violet-500/30 bg-violet-500/10 px-2.5 py-2">
              <Timer className="w-3.5 h-3.5 text-violet-300" />
              <span className="text-[11px] text-violet-100 tabular-nums flex-1">
                {gpu.autoShutdownEnabled === false
                  ? '已关闭自动关机，用完记得手动关机'
                  : `空闲 ${fmtCountdown(remaining)} 后自动关机`}
              </span>
              {gpu.autoShutdownEnabled === false ? null : (
                <button
                  type="button"
                  disabled={Boolean(busy)}
                  onClick={() => run('extend', () => postGpu('extend-idle', { add_seconds: 900 }))}
                  className="rounded-md border border-violet-400/40 bg-violet-500/20 hover:bg-violet-500/30 px-2 py-1 text-[11px] text-violet-100 cursor-pointer"
                >
                  +15分钟
                </button>
              )}
              <button
                type="button"
                disabled={Boolean(busy)}
                onClick={() => {
                  if (window.confirm('确定立即关停云端 4090 并切回本地 3060？')) {
                    run('shutdown', () => postGpu('shutdown', {}));
                  }
                }}
                className="inline-flex items-center gap-1 rounded-md border border-rose-500/40 bg-rose-500/15 hover:bg-rose-500/25 px-2 py-1 text-[11px] text-rose-100 cursor-pointer"
              >
                {busy === 'shutdown' ? <Loader2 className="w-3 h-3 animate-spin" /> : <Power className="w-3 h-3" />}
                <span>立即关机省钱</span>
              </button>
            </div>
          ) : null}

          <div className="space-y-2 rounded-lg border border-slate-800 bg-[#0c121e] p-2.5">
            <div className="flex items-center gap-1 rounded-lg border border-slate-800 bg-[#090d14] p-0.5">
              {[
                { v: 'manual_ssh', label: '快捷 SSH', Icon: Terminal },
                { v: 'pro_api', label: 'Pro API 自动开关机', Icon: KeyRound },
              ].map(({ v, label: l, Icon }) => (
                <button
                  key={v}
                  type="button"
                  onClick={() => setMode(v)}
                  className={`flex-1 inline-flex items-center justify-center gap-1 rounded-md px-2 py-1 text-[11px] cursor-pointer ${
                    mode === v ? 'bg-slate-700 text-white' : 'text-slate-400 hover:text-slate-200'
                  }`}
                >
                  <Icon className="w-3 h-3" />
                  <span>{l}</span>
                </button>
              ))}
            </div>
            {mode === 'manual_ssh' ? (
              <div className="space-y-1">
                <input
                  type="text"
                  value={sshCmd}
                  onChange={(e) => setSshCmd(e.target.value)}
                  placeholder={gpu.sshCommandHint || '粘贴 AutoDL 登录指令：ssh -p 28670 root@connect.xxx.com'}
                  className={`${inputCls} font-mono`}
                />
                <p className="text-[10px] text-slate-500">
                  需本机已配置 SSH 公钥免密登录。关机时远程执行 shutdown -h now。
                </p>
              </div>
            ) : (
              <div className="space-y-1.5">
                <input
                  type="password"
                  value={token}
                  onChange={(e) => setToken(e.target.value)}
                  placeholder="AutoDL 开发者 Token"
                  className={inputCls}
                />
                <input
                  type="text"
                  value={uuid}
                  onChange={(e) => setUuid(e.target.value)}
                  placeholder="容器实例 UUID（pro-xxxxxxxx）"
                  className={`${inputCls} font-mono`}
                />
              </div>
            )}
            <div className="grid grid-cols-[minmax(0,1fr)_92px] gap-2">
              <input
                type="text"
                value={localUrl}
                onChange={(e) => setLocalUrl(e.target.value)}
                placeholder="本地 ComfyUI：http://192.168.1.250:8188"
                className={`${inputCls} font-mono`}
              />
              <label className="flex items-center gap-1 text-[10px] text-slate-400">
                <Hourglass className="w-3 h-3" />
                <input
                  type="number"
                  min={1}
                  max={240}
                  value={idleMin}
                  onChange={(e) => setIdleMin(Math.max(1, Math.min(240, Number(e.target.value) || 15)))}
                  className="w-11 rounded border border-slate-700 bg-[#090d14] px-1 py-1 text-[11px] text-slate-100 tabular-nums"
                />
                分钟
              </label>
            </div>
            <label className="flex items-center gap-1.5 text-[11px] text-slate-300 cursor-pointer">
              <input type="checkbox" checked={autoOff} onChange={(e) => setAutoOff(e.target.checked)} />
              <span>闲置自动关机（关掉后只能手动关机，适合开发阶段）</span>
            </label>
            <button
              type="button"
              disabled={Boolean(busy)}
              onClick={saveConfig}
              className="w-full inline-flex items-center justify-center gap-1 rounded-lg border border-slate-700 bg-[#111827] hover:bg-slate-800 disabled:opacity-50 px-2 py-1.5 text-[11px] text-slate-200 cursor-pointer"
            >
              {busy === 'save' ? <Loader2 className="w-3 h-3 animate-spin" /> : <Cloud className="w-3 h-3" />}
              <span>保存算力配置</span>
            </button>
          </div>

          <p className="text-[10px] text-slate-500">
            云端回传通道：
            {gpu.ossRelay ? (
              <span className="text-emerald-300">阿里云 OSS 中转（快）</span>
            ) : (
              <span className="text-amber-300">SSH 隧道（约 20KB/s，未配置 OSS）</span>
            )}
          </p>
          {gpu.bootError ? (
            <p className="rounded-lg border border-rose-500/30 bg-rose-500/10 px-2.5 py-1.5 text-[11px] text-rose-200">
              {gpu.bootError}
            </p>
          ) : null}
          {gpu.lastEvent ? (
            <p className="text-[10px] text-slate-500 leading-relaxed">
              最近事件 · {new Date(gpu.lastEvent.ts * 1000).toLocaleTimeString()}：{gpu.lastEvent.text}
            </p>
          ) : null}
        </div>
      ) : null}
    </div>
  );
}
