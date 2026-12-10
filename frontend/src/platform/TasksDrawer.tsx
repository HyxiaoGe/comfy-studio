import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  CheckCircle2,
  Clock,
  Download,
  History,
  Loader2,
  Shield,
  Trash2,
  X,
  XCircle,
} from 'lucide-react';
import { studioApi } from '../api/client';
import type { TaskItem } from '../api/types';

interface Props {
  open: boolean;
  onClose: () => void;
  onSelectTask?: (task: TaskItem) => void;
}

export default function TasksDrawer({ open, onClose, onSelectTask }: Props) {
  const qc = useQueryClient();
  const { data: tasks = [], refetch, isFetching } = useQuery({
    queryKey: ['tasks-history'],
    queryFn: () => studioApi.listTasks(undefined, 40),
    enabled: open,
    refetchInterval: open ? 4000 : false,
  });

  const deleteMut = useMutation({
    mutationFn: (id: string) => studioApi.deleteTask(id),
    onSuccess: async () => {
      await qc.invalidateQueries({ queryKey: ['tasks-history'] });
      await qc.invalidateQueries({ queryKey: ['faceswap-recent-tasks'] });
    },
  });

  if (!open) return null;

  return (
    <div className="fixed inset-0 z-50 flex justify-end bg-black/60 backdrop-blur-xs" onClick={onClose}>
      <div
        className="w-full max-w-md bg-[#0b101b] border-l border-slate-800 h-full flex flex-col shadow-2xl"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-center justify-between border-b border-slate-800 px-5 py-4">
          <div className="flex items-center gap-2">
            <History className="h-4 w-4 text-indigo-400" />
            <h2 className="text-sm font-semibold text-slate-100">全局异步任务中心</h2>
          </div>
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={() => refetch()}
              className="text-xs text-slate-400 hover:text-slate-200 px-2 py-1 rounded hover:bg-slate-800"
            >
              {isFetching ? '刷新中...' : '刷新'}
            </button>
            <button
              type="button"
              onClick={onClose}
              className="rounded-lg p-1.5 text-slate-400 hover:bg-slate-800 hover:text-slate-200"
            >
              <X className="h-4 w-4" />
            </button>
          </div>
        </div>

        <div className="flex-1 overflow-y-auto p-4 space-y-3">
          {tasks.length === 0 ? (
            <div className="py-16 text-center text-sm text-slate-500">暂无任务记录</div>
          ) : (
            tasks.map((t) => (
              <div
                key={t.id}
                onClick={() => {
                  onSelectTask?.(t);
                  onClose();
                }}
                className="cursor-pointer rounded-xl border border-slate-800/90 bg-slate-900/50 p-3 hover:border-indigo-500/50 transition flex gap-3"
              >
                <div className="h-16 w-16 shrink-0 rounded-lg bg-slate-950 border border-slate-800 overflow-hidden flex items-center justify-center">
                  {t.result_url ? (
                    <img src={t.result_url} alt="result" className="h-full w-full object-cover" />
                  ) : t.status === 'running' || t.status === 'queued' ? (
                    <Loader2 className="h-5 w-5 animate-spin text-indigo-400" />
                  ) : (
                    <XCircle className="h-5 w-5 text-rose-400" />
                  )}
                </div>

                <div className="flex-1 min-w-0">
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-xs font-medium text-slate-200 truncate">
                      {t.module === 'universe'
                        ? `平行宇宙 · ${t.output_json?.theme_title || '剧照'}`
                        : t.module === 'face_swap'
                          ? '图片 AI 换脸'
                          : t.module}
                    </span>
                    {t.status === 'succeeded' && (
                      <span className="inline-flex items-center gap-1 text-[11px] text-emerald-400">
                        <CheckCircle2 className="h-3 w-3" /> 完成
                      </span>
                    )}
                    {(t.status === 'running' || t.status === 'queued') && (
                      <span className="inline-flex items-center gap-1 text-[11px] text-indigo-400">
                        <Clock className="h-3 w-3" /> {t.progress}%
                      </span>
                    )}
                    {t.status === 'failed' && (
                      <span className="inline-flex items-center gap-1 text-[11px] text-rose-400">
                        <XCircle className="h-3 w-3" /> 失败
                      </span>
                    )}
                  </div>

                  <p className="mt-1 text-[11px] text-slate-400 truncate">
                    {t.error_message || t.stage_message}
                  </p>

                  <div className="mt-1.5 flex items-center justify-between text-[10px] text-slate-500">
                    <span className="inline-flex items-center gap-1">
                      <Shield className="h-2.5 w-2.5" />
                      {t.network_mode === 'lan_only' ? '局域网不出网' : '联网模式'} · {t.provider_name}
                    </span>
                    <div className="flex items-center gap-2">
                      {t.result_url && (
                        <a
                          href={t.result_url}
                          download={`swap_${t.id.slice(0, 8)}.png`}
                          onClick={(e) => e.stopPropagation()}
                          className="inline-flex items-center gap-0.5 text-indigo-400 hover:text-indigo-300"
                        >
                          <Download className="h-3 w-3" /> 下载
                        </a>
                      )}
                      <button
                        type="button"
                        onClick={(e) => {
                          e.stopPropagation();
                          deleteMut.mutate(t.id);
                        }}
                        className="inline-flex items-center gap-0.5 text-slate-500 hover:text-rose-400"
                        title="物理删除此任务及关联临时图片"
                      >
                        <Trash2 className="h-3 w-3" /> 销毁
                      </button>
                    </div>
                  </div>
                </div>
              </div>
            ))
          )}
        </div>
      </div>
    </div>
  );
}
