import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  CheckCircle2,
  CloudOff,
  Cpu,
  Globe,
  RefreshCw,
  Server,
  ShieldCheck,
  X,
  XCircle,
} from 'lucide-react';
import { useState } from 'react';
import { studioApi } from '../api/client';
import type { NetworkMode } from '../api/types';

interface Props {
  open: boolean;
  onClose: () => void;
}

export default function ComputeSettingsModal({ open, onClose }: Props) {
  const qc = useQueryClient();
  const { data, isFetching, refetch } = useQuery({
    queryKey: ['providers-status'],
    queryFn: studioApi.getProvidersStatus,
    enabled: open,
  });

  const [draftUrl, setDraftUrl] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const comfyUrl = draftUrl ?? data?.lan_comfyui_url ?? '';

  const updateMut = useMutation({
    mutationFn: (patch: { network_mode?: NetworkMode; lan_comfyui_url?: string }) =>
      studioApi.patchSettings(patch),
    onSuccess: async () => {
      setErrorMsg(null);
      await qc.invalidateQueries({ queryKey: ['runtime-settings'] });
      await qc.invalidateQueries({ queryKey: ['providers-status'] });
    },
    onError: (err: Error) => {
      setErrorMsg(err.message);
    },
  });

  if (!open) return null;

  const currentMode = data?.network_mode ?? 'lan_only';

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 backdrop-blur-sm p-4"
      onClick={onClose}
    >
      <div
        className="w-full max-w-2xl rounded-2xl border border-slate-800 bg-[#0d131f] shadow-2xl overflow-hidden"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-center justify-between border-b border-slate-800/80 px-6 py-4">
          <div className="flex items-center gap-2.5">
            <Cpu className="h-5 w-5 text-indigo-400" />
            <h2 className="text-base font-semibold text-slate-100">网络围栏与算力网关配置</h2>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg p-1.5 text-slate-400 hover:bg-slate-800 hover:text-slate-200"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <div className="space-y-6 p-6 max-h-[80vh] overflow-y-auto">
          {/* Network Mode Switcher */}
          <div>
            <label className="block text-xs font-medium uppercase tracking-wider text-slate-400 mb-2.5">
              系统运行安全模式
            </label>
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
              <button
                type="button"
                onClick={() => updateMut.mutate({ network_mode: 'lan_only' })}
                className={`flex flex-col items-start rounded-xl border p-4 text-left transition ${
                  currentMode === 'lan_only'
                    ? 'border-emerald-500/60 bg-emerald-500/10'
                    : 'border-slate-800 bg-slate-900/50 hover:border-slate-700'
                }`}
              >
                <div className="flex items-center gap-2 font-medium text-sm text-emerald-300">
                  <ShieldCheck className="h-4 w-4" />
                  局域网隐私模式（数据不出网）
                </div>
                <p className="mt-1.5 text-xs text-slate-400 leading-relaxed">
                  网关强制校验 RFC1918 私网 IP，物理熔断一切公网 API 与云算力请求，敏感人像 100% 留存内网。
                </p>
              </button>

              <button
                type="button"
                onClick={() => updateMut.mutate({ network_mode: 'online' })}
                className={`flex flex-col items-start rounded-xl border p-4 text-left transition ${
                  currentMode === 'online'
                    ? 'border-indigo-500/60 bg-indigo-500/10'
                    : 'border-slate-800 bg-slate-900/50 hover:border-slate-700'
                }`}
              >
                <div className="flex items-center gap-2 font-medium text-sm text-indigo-300">
                  <Globe className="h-4 w-4" />
                  联网增强模式（混合云算力）
                </div>
                <p className="mt-1.5 text-xs text-slate-400 leading-relaxed">
                  保留局域网 3060 优先调度的同时，解锁商用大模型 API 与 AutoDL 4090 弹性云算力池。
                </p>
              </button>
            </div>
          </div>

          {/* LAN ComfyUI Endpoint */}
          <div>
            <label className="block text-xs font-medium uppercase tracking-wider text-slate-400 mb-2">
              局域网常驻 ComfyUI 地址
            </label>
            <div className="flex gap-2">
              <input
                type="text"
                value={comfyUrl}
                onChange={(e) => setDraftUrl(e.target.value)}
                placeholder="http://192.168.1.250:8188"
                className="flex-1 rounded-xl border border-slate-700/80 bg-slate-900/90 px-3.5 py-2 text-sm text-slate-100 focus:border-indigo-500 focus:outline-none"
              />
              <button
                type="button"
                disabled={updateMut.isPending}
                onClick={() => updateMut.mutate({ lan_comfyui_url: comfyUrl })}
                className="rounded-xl bg-indigo-600 px-4 py-2 text-sm font-medium text-white hover:bg-indigo-500 disabled:opacity-50"
              >
                保存并探测
              </button>
              <button
                type="button"
                onClick={() => refetch()}
                className="rounded-xl border border-slate-700 bg-slate-800/70 px-3 py-2 text-slate-300 hover:bg-slate-800"
                title="重新探测节点"
              >
                <RefreshCw className={`h-4 w-4 ${isFetching ? 'animate-spin' : ''}`} />
              </button>
            </div>
            {errorMsg && <p className="mt-2 text-xs text-rose-400">{errorMsg}</p>}
          </div>

          {/* Providers Status List */}
          <div>
            <label className="block text-xs font-medium uppercase tracking-wider text-slate-400 mb-2.5">
              已注册算力通道实时状态
            </label>
            <div className="space-y-2.5">
              {(data?.providers ?? []).map((p) => (
                <div
                  key={p.name}
                  className="flex items-start justify-between rounded-xl border border-slate-800/90 bg-slate-900/50 p-3.5"
                >
                  <div className="space-y-1">
                    <div className="flex items-center gap-2">
                      <Server className="h-4 w-4 text-slate-400" />
                      <span className="text-sm font-medium text-slate-100">{p.display_name}</span>
                      <span className="rounded-md bg-slate-800 px-2 py-0.5 text-[11px] text-slate-400 uppercase">
                        {p.locality}
                      </span>
                    </div>
                    <p className="text-xs text-slate-400">{p.reason}</p>
                    {p.details?.face_restore_models && p.details.face_restore_models.length > 0 && (
                      <p className="text-[11px] text-slate-500">
                        已就绪修复模型：{p.details.face_restore_models.join(' · ')}
                      </p>
                    )}
                  </div>
                  <div className="shrink-0">
                    {p.blocked_by_mode ? (
                      <span className="inline-flex items-center gap-1 rounded-full bg-amber-500/15 px-2.5 py-1 text-xs text-amber-300">
                        <CloudOff className="h-3.5 w-3.5" />
                        已熔断
                      </span>
                    ) : p.available ? (
                      <span className="inline-flex items-center gap-1 rounded-full bg-emerald-500/15 px-2.5 py-1 text-xs text-emerald-300">
                        <CheckCircle2 className="h-3.5 w-3.5" />
                        就绪
                      </span>
                    ) : (
                      <span className="inline-flex items-center gap-1 rounded-full bg-rose-500/15 px-2.5 py-1 text-xs text-rose-300">
                        <XCircle className="h-3.5 w-3.5" />
                        不可用
                      </span>
                    )}
                  </div>
                </div>
              ))}
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
