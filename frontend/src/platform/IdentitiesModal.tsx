import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Loader2, Plus, Trash2, Upload, UserCheck, Users, X } from 'lucide-react';
import { useRef, useState } from 'react';
import { studioApi } from '../api/client';
import type { Identity, MediaAsset } from '../api/types';
import { pickPrimaryFaceIndex } from '../modules/face-swap/store';

interface Props {
  open: boolean;
  onClose: () => void;
  onSelectIdentity?: (identity: Identity) => void;
}

export default function IdentitiesModal({ open, onClose, onSelectIdentity }: Props) {
  const qc = useQueryClient();
  const fileRef = useRef<HTMLInputElement | null>(null);

  const [draftAssets, setDraftAssets] = useState<MediaAsset[]>([]);
  const [selectedFaceIdx, setSelectedFaceIdx] = useState(0);
  const [name, setName] = useState('');
  const [description, setDescription] = useState('');
  const [errMsg, setErrMsg] = useState<string | null>(null);

  const { data: identities = [], isLoading } = useQuery({
    queryKey: ['identities'],
    queryFn: studioApi.listIdentities,
    enabled: open,
  });

  const uploadMut = useMutation({
    mutationFn: async (files: File[]) => {
      const list: MediaAsset[] = [];
      for (const f of files.slice(0, 5)) {
        list.push(await studioApi.uploadMedia(f, true));
      }
      return list;
    },
    onSuccess: (assets) => {
      if (assets.length === 0) return;
      setDraftAssets((prev) => [...prev, ...assets].slice(0, 5));
      if (draftAssets.length === 0) {
        setSelectedFaceIdx(pickPrimaryFaceIndex(assets[0].detected_faces));
        if (!name) {
          setName(assets[0].filename.replace(/\.[^.]+$/, ''));
        }
      }
      setErrMsg(
        assets[0].detected_faces.length === 0
          ? '注意：首图中未检测到清晰正脸，建议更换正面清晰人像'
          : null,
      );
    },
    onError: (e: Error) => setErrMsg(e.message),
  });

  const createMut = useMutation({
    mutationFn: () => {
      if (draftAssets.length === 0) throw new Error('请先上传 1~5 张人物照片');
      return studioApi.createIdentity({
        name: name.trim(),
        description: description.trim(),
        primary_asset_id: draftAssets[0].id,
        additional_asset_ids: draftAssets.slice(1).map((a) => a.id),
        face_index: selectedFaceIdx,
      });
    },
    onSuccess: async () => {
      setDraftAssets([]);
      setName('');
      setDescription('');
      setErrMsg(null);
      await qc.invalidateQueries({ queryKey: ['identities'] });
    },
    onError: (e: Error) => setErrMsg(e.message),
  });

  const deleteMut = useMutation({
    mutationFn: (id: string) => studioApi.deleteIdentity(id),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['identities'] }),
  });

  if (!open) return null;

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 backdrop-blur-sm p-4"
      onClick={onClose}
    >
      <div
        className="w-full max-w-3xl rounded-2xl border border-slate-800 bg-[#0d131f] shadow-2xl overflow-hidden flex flex-col max-h-[85vh]"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-center justify-between border-b border-slate-800 px-6 py-4">
          <div className="flex items-center gap-2.5">
            <Users className="h-5 w-5 text-indigo-400" />
            <div>
              <h2 className="text-base font-semibold text-slate-100">公共人物 / 演员人脸库</h2>
              <p className="text-xs text-slate-400">
                支持为同一人物上传 1~5 张不同角度照片融合特征，跨图片换脸、视频换脸与短剧共享
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg p-1.5 text-slate-400 hover:bg-slate-800 hover:text-slate-200"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <div className="p-6 overflow-y-auto space-y-6">
          {/* New Identity Creator */}
          <div className="rounded-xl border border-slate-800/90 bg-slate-900/50 p-4 space-y-4">
            <div className="flex items-center justify-between">
              <span className="text-xs font-semibold uppercase tracking-wider text-slate-400">
                新增人物分身（推荐选 2~5 张不同角度正/侧脸）
              </span>
              <input
                ref={fileRef}
                type="file"
                accept="image/*"
                multiple
                className="hidden"
                onChange={(e) => {
                  const files = Array.from(e.target.files ?? []);
                  if (files.length > 0) uploadMut.mutate(files);
                  e.target.value = '';
                }}
              />
              <button
                type="button"
                onClick={() => fileRef.current?.click()}
                disabled={uploadMut.isPending || draftAssets.length >= 5}
                className="inline-flex items-center gap-1.5 rounded-lg bg-slate-800 px-3 py-1.5 text-xs font-medium text-slate-200 hover:bg-slate-700 disabled:opacity-50"
              >
                {uploadMut.isPending ? (
                  <Loader2 className="h-3.5 w-3.5 animate-spin" />
                ) : (
                  <Upload className="h-3.5 w-3.5" />
                )}
                {draftAssets.length > 0 ? `继续添加照片 (${draftAssets.length}/5)` : '选择人物照片 (支持多选)'}
              </button>
            </div>

            {draftAssets.length > 0 && (
              <div className="space-y-3 pt-1">
                <div className="flex gap-2.5 flex-wrap">
                  {draftAssets.map((a, idx) => (
                    <div
                      key={a.id}
                      className="relative h-20 w-20 rounded-xl overflow-hidden border border-slate-700 bg-slate-950 group"
                    >
                      <img src={a.url} alt={a.filename} className="h-full w-full object-cover" />
                      <button
                        type="button"
                        onClick={() =>
                          setDraftAssets((prev) => prev.filter((_, i) => i !== idx))
                        }
                        className="absolute top-1 right-1 rounded-full bg-black/75 p-0.5 text-slate-300 hover:text-rose-400"
                      >
                        <X className="h-3 w-3" />
                      </button>
                    </div>
                  ))}
                </div>

                <div className="flex flex-col sm:flex-row gap-2.5">
                  <input
                    type="text"
                    value={name}
                    onChange={(e) => setName(e.target.value)}
                    placeholder="人物名称（如：林晓 / 本人分身）"
                    className="sm:w-52 rounded-lg border border-slate-700 bg-slate-900 px-3 py-2 text-sm text-slate-100 focus:border-indigo-500 focus:outline-none"
                  />
                  <input
                    type="text"
                    value={description}
                    onChange={(e) => setDescription(e.target.value)}
                    placeholder="备注标签（可选）"
                    className="flex-1 rounded-lg border border-slate-700 bg-slate-900 px-3 py-2 text-sm text-slate-100 focus:border-indigo-500 focus:outline-none"
                  />
                  <button
                    type="button"
                    disabled={!name.trim() || createMut.isPending}
                    onClick={() => createMut.mutate()}
                    className="inline-flex items-center justify-center gap-1.5 rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium text-white hover:bg-indigo-500 disabled:opacity-50"
                  >
                    <Plus className="h-4 w-4" />
                    入库保存 ({draftAssets.length}张)
                  </button>
                </div>
              </div>
            )}

            {errMsg && <p className="text-xs text-amber-400">{errMsg}</p>}
          </div>

          {/* Saved Identities Grid */}
          <div>
            <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-400 mb-3">
              已保存人物（{identities.length}）
            </h3>
            {isLoading ? (
              <div className="py-12 text-center text-sm text-slate-500">加载中...</div>
            ) : identities.length === 0 ? (
              <div className="rounded-xl border border-dashed border-slate-800 py-10 text-center text-sm text-slate-500">
                暂无保存的人物分身
              </div>
            ) : (
              <div className="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-4 gap-3.5">
                {identities.map((ident) => {
                  const refCount = ident.reference_urls?.length || 1;
                  return (
                    <div
                      key={ident.id}
                      className="group relative rounded-xl border border-slate-800 bg-slate-900/60 overflow-hidden hover:border-indigo-500/60 transition"
                    >
                      <div className="relative aspect-[4/4] bg-slate-950 overflow-hidden">
                        <img
                          src={ident.asset_url}
                          alt={ident.name}
                          className="h-full w-full object-cover group-hover:scale-105 transition duration-300"
                        />
                        {refCount > 1 && (
                          <span className="absolute bottom-2 right-2 rounded-md bg-black/75 px-1.5 py-0.5 text-[10px] font-medium text-indigo-300">
                            {refCount} 张融合
                          </span>
                        )}
                      </div>
                      <div className="p-2.5">
                        <div className="truncate text-sm font-medium text-slate-100">
                          {ident.name}
                        </div>
                        {ident.description && (
                          <div className="truncate text-[11px] text-slate-400 mt-0.5">
                            {ident.description}
                          </div>
                        )}
                        <div className="mt-2 flex items-center justify-between gap-1.5">
                          {onSelectIdentity && (
                            <button
                              type="button"
                              onClick={() => {
                                onSelectIdentity(ident);
                                onClose();
                              }}
                              className="flex-1 inline-flex items-center justify-center gap-1 rounded-lg bg-indigo-600/20 border border-indigo-500/40 px-2 py-1 text-xs font-medium text-indigo-300 hover:bg-indigo-600 hover:text-white transition"
                            >
                              <UserCheck className="h-3.5 w-3.5" />
                              选用
                            </button>
                          )}
                          <button
                            type="button"
                            onClick={() => deleteMut.mutate(ident.id)}
                            className="rounded-lg p-1 text-slate-500 hover:bg-rose-500/15 hover:text-rose-400"
                            title="删除人物"
                          >
                            <Trash2 className="h-3.5 w-3.5" />
                          </button>
                        </div>
                      </div>
                    </div>
                  );
                })}
              </div>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
