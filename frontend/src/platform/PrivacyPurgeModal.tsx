import { useMutation, useQueryClient } from '@tanstack/react-query';
import { CheckCircle2, Eraser, Loader2, ShieldAlert, Trash2, X } from 'lucide-react';
import { useState } from 'react';
import { studioApi } from '../api/client';
import type { PrivacyPurgeResponse } from '../api/types';
import { useFaceSwapStore } from '../modules/face-swap/store';

interface Props {
  open: boolean;
  onClose: () => void;
}

export default function PrivacyPurgeModal({ open, onClose }: Props) {
  const qc = useQueryClient();
  const resetWorkspace = useFaceSwapStore((s) => s.resetWorkspace);

  const [includeIdentities, setIncludeIdentities] = useState(false);
  const [receipt, setReceipt] = useState<PrivacyPurgeResponse | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const purgeMut = useMutation({
    mutationFn: () => studioApi.purgeWorkspaceTraces(includeIdentities),
    onSuccess: async (res) => {
      setErrorMsg(null);
      setReceipt(res);
      resetWorkspace(includeIdentities);
      await qc.invalidateQueries({ queryKey: ['faceswap-recent-tasks'] });
      await qc.invalidateQueries({ queryKey: ['tasks-history'] });
      await qc.invalidateQueries({ queryKey: ['identities'] });
    },
    onError: (err: Error) => {
      setErrorMsg(err.message);
    },
  });

  if (!open) return null;

  const handleClose = () => {
    setReceipt(null);
    setErrorMsg(null);
    onClose();
  };

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 backdrop-blur-sm p-4"
      onClick={handleClose}
    >
      <div
        className="w-full max-w-lg rounded-2xl border border-slate-800 bg-[#0d131f] shadow-2xl overflow-hidden"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-center justify-between border-b border-slate-800 px-6 py-4">
          <div className="flex items-center gap-2.5">
            <Eraser className="h-5 w-5 text-rose-400" />
            <h2 className="text-base font-semibold text-slate-100">一键无痕彻底清理</h2>
          </div>
          <button
            type="button"
            onClick={handleClose}
            className="rounded-lg p-1.5 text-slate-400 hover:bg-slate-800 hover:text-slate-200"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <div className="p-6 space-y-5">
          {receipt ? (
            <div className="space-y-4">
              <div className="rounded-xl border border-emerald-500/40 bg-emerald-500/10 p-4 space-y-2.5">
                <div className="flex items-center gap-2 text-sm font-semibold text-emerald-300">
                  <CheckCircle2 className="h-4 w-4" />
                  所有痕迹已彻底物理粉碎
                </div>
                <ul className="text-xs text-slate-300 space-y-1.5 pl-1">
                  <li>• 本地 / 对象存储物理销毁图片文件：{receipt.deleted_assets} 个</li>
                  <li>• 清除历史任务与人脸框坐标记录：{receipt.deleted_tasks} 条</li>
                  {receipt.deleted_identities > 0 && (
                    <li>• 清空已保存的公共人物档案：{receipt.deleted_identities} 位</li>
                  )}
                  <li>
                    • 3060 ComfyUI 远端缓存擦除：
                    {receipt.remote_comfy_cleaned
                      ? `已清空运行队列历史并物理删除 ${receipt.remote_deleted_files} 个残留文件`
                      : '算力机当前未响应（下次换脸结束后也会自动清理单次副本）'}
                  </li>
                </ul>
              </div>
              <button
                type="button"
                onClick={handleClose}
                className="w-full rounded-xl bg-slate-800 py-2.5 text-sm font-medium text-slate-100 hover:bg-slate-700 transition"
              >
                完成
              </button>
            </div>
          ) : (
            <>
              <div className="rounded-xl border border-rose-500/30 bg-rose-500/10 p-4 flex items-start gap-3">
                <ShieldAlert className="h-5 w-5 text-rose-400 shrink-0 mt-0.5" />
                <div className="text-xs text-slate-300 leading-relaxed space-y-1">
                  <div className="font-semibold text-rose-200">执行后不可恢复，将同步销毁三端数据：</div>
                  <div>1. 本机磁盘 / MinIO 中的原图、底图与换脸结果图</div>
                  <div>2. 数据库中的人脸框特征、媒体元数据与任务记录</div>
                  <div>3. 内网 3060 ComfyUI 的 input / output / temp 副本及运行历史</div>
                </div>
              </div>

              <label className="flex items-center gap-2.5 cursor-pointer select-none rounded-xl border border-slate-800 bg-slate-900/60 px-3.5 py-3 text-xs text-slate-300 hover:border-slate-700">
                <input
                  type="checkbox"
                  checked={includeIdentities}
                  onChange={(e) => setIncludeIdentities(e.target.checked)}
                  className="h-4 w-4 rounded accent-rose-500"
                />
                <span>同时清空「公共人物库」中已主动保存的人物分身</span>
              </label>

              {errorMsg && <p className="text-xs text-rose-400">{errorMsg}</p>}

              <div className="flex items-center justify-end gap-2.5 pt-1">
                <button
                  type="button"
                  onClick={handleClose}
                  className="rounded-xl border border-slate-700 bg-slate-800/70 px-4 py-2 text-xs font-medium text-slate-300 hover:bg-slate-800"
                >
                  取消
                </button>
                <button
                  type="button"
                  disabled={purgeMut.isPending}
                  onClick={() => purgeMut.mutate()}
                  className="inline-flex items-center gap-1.5 rounded-xl bg-rose-600 px-4 py-2 text-xs font-semibold text-white hover:bg-rose-500 disabled:opacity-50 cursor-pointer"
                >
                  {purgeMut.isPending ? (
                    <Loader2 className="h-3.5 w-3.5 animate-spin" />
                  ) : (
                    <Trash2 className="h-3.5 w-3.5" />
                  )}
                  立即彻底粉碎
                </button>
              </div>
            </>
          )}
        </div>
      </div>
    </div>
  );
}
