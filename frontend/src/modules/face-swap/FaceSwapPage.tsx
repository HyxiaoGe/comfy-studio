import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  AlertCircle,
  BookmarkPlus,
  Check,
  ChevronDown,
  ImagePlus,
  Library,
  Loader2,
  Plus,
  ShieldCheck,
  SlidersHorizontal,
  Sparkles,
  Trash2,
  Upload,
  Users,
  Wand2,
  X,
} from 'lucide-react';
import { useEffect, useRef, useState } from 'react';
import { studioApi, subscribeTaskSSE } from '../../api/client';
import type {
  HyperSwapModelChoice,
  MediaAsset,
  ProviderChoice,
  RestoreModelChoice,
} from '../../api/types';
import { usePlatformUIStore } from '../../platform/store';
import BeforeAfterSlider from './BeforeAfterSlider';
import StockGalleryModal, { type GalleryTargetSlot } from './StockGalleryModal';
import { useFaceSwapStore } from './store';
import TargetFaceCanvas, { type BoundSourceDisplay } from './TargetFaceCanvas';

export default function FaceSwapPage() {
  const qc = useQueryClient();
  const { setIdentitiesModalOpen } = usePlatformUIStore();
  const {
    activeSource,
    targetAsset,
    activeFaceIndex,
    bindings,
    provider,
    swapperModel,
    likenessBoost,
    colorMatchStrength,
    occlusionProtect,
    restoreModel,
    restoreVisibility,
    codeformerWeight,
    currentTask,
    stageTab,
    setActiveSource,
    addSourceAssets,
    removeSourcePhotoAt,
    setTargetAssetWithAutoBind,
    setActiveFaceIndex,
    bindFace,
    unbindFace,
    setProvider,
    setSwapperModel,
    setLikenessBoost,
    setColorMatchStrength,
    setOcclusionProtect,
    setRestoreModel,
    setRestoreVisibility,
    setCodeformerWeight,
    setCurrentTask,
    setStageTab,
    inspectHistoricalTask,
  } = useFaceSwapStore();

  const sourceInputRef = useRef<HTMLInputElement | null>(null);
  const appendSourceInputRef = useRef<HTMLInputElement | null>(null);
  const targetInputRef = useRef<HTMLInputElement | null>(null);
  const sseCleanupRef = useRef<(() => void) | null>(null);

  const [saveName, setSaveName] = useState('');
  const [savedToast, setSavedToast] = useState(false);
  const [showAdvanced, setShowAdvanced] = useState(false);
  const [gallerySlot, setGallerySlot] = useState<GalleryTargetSlot | null>(null);
  const [errorBanner, setErrorBanner] = useState<string | null>(null);

  const handleGalleryImported = (
    asset: MediaAsset,
    displayTitle: string,
    slot: GalleryTargetSlot,
  ) => {
    setErrorBanner(null);
    if (slot === 'target') {
      setTargetAssetWithAutoBind(asset);
    } else {
      const append = slot === 'source_append';
      const namedAsset: MediaAsset = { ...asset, filename: `${displayTitle}.jpg` };
      if (!append) {
        setSaveName(displayTitle);
      }
      setSavedToast(false);
      addSourceAssets([namedAsset], append);
    }
  };

  const { data: recentTasks = [] } = useQuery({
    queryKey: ['faceswap-recent-tasks'],
    queryFn: () => studioApi.listTasks('face_swap', 8),
  });

  useEffect(() => {
    return () => {
      sseCleanupRef.current?.();
    };
  }, []);

  const uploadSourcesMut = useMutation({
    mutationFn: async ({ files, append }: { files: File[]; append: boolean }) => {
      const uploaded = [];
      for (const f of files.slice(0, 5)) {
        uploaded.push(await studioApi.uploadMedia(f, true));
      }
      return { uploaded, append };
    },
    onSuccess: ({ uploaded, append }) => {
      setErrorBanner(null);
      if (uploaded.length > 0 && !append) {
        setSaveName(uploaded[0].filename.replace(/\.[^.]+$/, ''));
      }
      setSavedToast(false);
      addSourceAssets(uploaded, append);
    },
    onError: (e: Error) => setErrorBanner(e.message),
  });

  const uploadTargetMut = useMutation({
    mutationFn: (file: File) => studioApi.uploadMedia(file, true),
    onSuccess: (asset) => {
      setErrorBanner(null);
      setTargetAssetWithAutoBind(asset);
    },
    onError: (e: Error) => setErrorBanner(e.message),
  });

  const saveAsIdentityMut = useMutation({
    mutationFn: () => {
      const ids =
        activeSource?.sourceAssetIds ??
        (activeSource?.sourceAssetId ? [activeSource.sourceAssetId] : []);
      if (ids.length === 0) {
        throw new Error('该人物已在人物库中');
      }
      const cleanDefault = (activeSource?.label || '常用人物').replace(/\s*\(\d+张\)$/, '');
      return studioApi.createIdentity({
        name: (saveName || cleanDefault).trim(),
        primary_asset_id: ids[0],
        additional_asset_ids: ids.slice(1, 5),
        face_index: activeSource?.sourceFaceIndex ?? 0,
      });
    },
    onSuccess: async (ident) => {
      setSavedToast(true);
      const count = ident.reference_urls?.length || 1;
      const upgraded: BoundSourceDisplay = {
        label: count > 1 ? `${ident.name} (${count}张)` : ident.name,
        thumbUrl: ident.asset_url,
        thumbUrls: ident.reference_urls?.length ? ident.reference_urls : [ident.asset_url],
        identityId: ident.id,
        sourceFaceIndex: ident.face_index,
      };
      setActiveSource(upgraded);
      await qc.invalidateQueries({ queryKey: ['identities'] });
    },
    onError: (e: Error) => setErrorBanner(e.message),
  });

  const submitJobMut = useMutation({
    mutationFn: async () => {
      if (!targetAsset) throw new Error('请先上传目标底图');
      const entries = Object.entries(bindings);
      if (entries.length === 0) {
        if (!activeSource) throw new Error('请先选择或上传源人脸');
        entries.push(['0', activeSource]);
      }

      const mappings = entries.map(([idxStr, b]) => ({
        target_face_index: Number(idxStr),
        source_asset_id: b.sourceAssetId,
        source_asset_ids: b.sourceAssetIds,
        identity_id: b.identityId,
        source_face_index: b.sourceFaceIndex,
      }));

      return studioApi.submitFaceSwapJob({
        target_asset_id: targetAsset.id,
        mappings,
        provider,
        swapper_model: swapperModel,
        likeness_boost: likenessBoost,
        color_match_strength: colorMatchStrength,
        occlusion_protect: occlusionProtect,
        face_restore_model: restoreModel,
        face_restore_visibility: restoreVisibility,
        codeformer_weight: codeformerWeight,
      });
    },
    onSuccess: (task) => {
      setErrorBanner(null);
      setCurrentTask(task);
      sseCleanupRef.current?.();
      sseCleanupRef.current = subscribeTaskSSE(
        task.id,
        async (updated) => {
          setCurrentTask(updated);
          if (updated.status === 'succeeded') {
            setStageTab('compare');
            await qc.invalidateQueries({ queryKey: ['faceswap-recent-tasks'] });
            await qc.invalidateQueries({ queryKey: ['tasks-history'] });
          } else if (updated.status === 'failed') {
            setErrorBanner(updated.error_message || '换脸任务执行失败');
            await qc.invalidateQueries({ queryKey: ['faceswap-recent-tasks'] });
          }
        },
        async () => {
          try {
            const latest = await studioApi.getTask(task.id);
            setCurrentTask(latest);
            if (latest.status === 'succeeded') setStageTab('compare');
          } catch {
            // ignore
          }
        },
      );
    },
    onError: (e: Error) => setErrorBanner(e.message),
  });

  const isRunning =
    submitJobMut.isPending ||
    currentTask?.status === 'queued' ||
    currentTask?.status === 'running';

  const boundCount = Object.keys(bindings).length;
  const compareBeforeUrl = currentTask?.output_json?.target_url || targetAsset?.url || '';
  const compareAfterUrl = currentTask?.result_url || '';
  const sourceThumbs = activeSource
    ? activeSource.thumbUrls ?? [activeSource.thumbUrl]
    : [];

  return (
    <div className="max-w-[1440px] mx-auto p-6 grid grid-cols-1 lg:grid-cols-12 gap-6">
      {/* Left Control Panel */}
      <div className="lg:col-span-4 space-y-5">
        {/* Step 1: Multi-Angle Source Face Selection */}
        <section className="rounded-2xl border border-slate-800/90 bg-[#0c121e] p-4 space-y-3.5">
          <div className="flex items-center justify-between gap-2">
            <h2 className="text-sm font-semibold text-slate-100 flex items-center gap-2">
              <span className="flex h-5 w-5 items-center justify-center rounded-full bg-indigo-500/20 text-xs font-bold text-indigo-300">
                1
              </span>
              源人脸 A（本地上传或免版权图库）
            </h2>
            <div className="flex items-center gap-1.5 shrink-0">
              <button
                type="button"
                onClick={() => setGallerySlot('source')}
                className="inline-flex items-center gap-1 rounded-lg border border-amber-500/35 bg-amber-500/10 px-2.5 py-1 text-xs font-medium text-amber-300 hover:bg-amber-500/20 transition cursor-pointer"
              >
                <Library className="h-3.5 w-3.5" />
                热梗名人库
              </button>
              <button
                type="button"
                onClick={() => setIdentitiesModalOpen(true)}
                className="inline-flex items-center gap-1 rounded-lg border border-indigo-500/30 bg-indigo-500/10 px-2.5 py-1 text-xs font-medium text-indigo-300 hover:bg-indigo-500/20 transition cursor-pointer"
              >
                <Users className="h-3.5 w-3.5" />
                人物库
              </button>
            </div>
          </div>

          <input
            ref={sourceInputRef}
            type="file"
            accept="image/*"
            multiple
            className="hidden"
            onChange={(e) => {
              const files = Array.from(e.target.files ?? []);
              if (files.length > 0) uploadSourcesMut.mutate({ files, append: false });
              e.target.value = '';
            }}
          />
          <input
            ref={appendSourceInputRef}
            type="file"
            accept="image/*"
            multiple
            className="hidden"
            onChange={(e) => {
              const files = Array.from(e.target.files ?? []);
              if (files.length > 0) uploadSourcesMut.mutate({ files, append: true });
              e.target.value = '';
            }}
          />

          {!activeSource ? (
            <div className="space-y-2">
              <button
                type="button"
                disabled={uploadSourcesMut.isPending}
                onClick={() => sourceInputRef.current?.click()}
                className="w-full rounded-xl border border-dashed border-slate-700 bg-slate-900/50 py-5 px-4 flex flex-col items-center justify-center gap-2 text-slate-400 hover:border-indigo-500/60 hover:text-slate-200 transition cursor-pointer"
              >
                {uploadSourcesMut.isPending ? (
                  <Loader2 className="h-6 w-6 animate-spin text-indigo-400" />
                ) : (
                  <Upload className="h-6 w-6 text-indigo-400" />
                )}
                <span className="text-xs font-medium text-slate-200">
                  点击上传本地源人脸照片（支持多选 1~5 张不同角度融合）
                </span>
                <span className="text-[11px] text-slate-500 text-center">
                  多张正脸 + 微侧脸均值融合可大幅消除自拍畸变，显著提升神似度
                </span>
              </button>
              <button
                type="button"
                onClick={() => setGallerySlot('source')}
                className="w-full rounded-xl border border-amber-500/30 bg-amber-500/10 py-2 px-3 flex items-center justify-center gap-1.5 text-xs font-medium text-amber-200 hover:bg-amber-500/20 transition cursor-pointer"
              >
                <Library className="h-3.5 w-3.5 text-amber-400" />
                或直接挑甲亢哥 / 马斯克 / 特朗普 / 老黄等热梗名人来换脸
              </button>
            </div>
          ) : (
            <div className="space-y-3">
              <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-3 space-y-2.5">
                <div className="flex items-center justify-between gap-2">
                  <div className="min-w-0">
                    <div className="text-sm font-medium text-slate-100 truncate">
                      {activeSource.label}
                    </div>
                    <div className="text-[11px] text-emerald-400/90 mt-0.5">
                      {sourceThumbs.length > 1
                        ? `已启用 ${sourceThumbs.length} 张照片特征融合`
                        : '单张源脸（建议再补 1~3 张其他角度更像）'}
                    </div>
                  </div>
                  <button
                    type="button"
                    onClick={() => sourceInputRef.current?.click()}
                    className="rounded-lg border border-slate-700 bg-slate-800 px-2.5 py-1 text-xs text-slate-200 hover:bg-slate-700 shrink-0"
                  >
                    重选
                  </button>
                </div>

                {/* Multi-Photo Thumbnails Strip */}
                <div className="flex items-center gap-2 flex-wrap pt-0.5">
                  {sourceThumbs.map((url, idx) => (
                    <div
                      key={`${url}_${idx}`}
                      className="relative h-14 w-14 rounded-lg overflow-hidden border border-slate-700 group"
                    >
                      <img src={url} alt={`ref-${idx}`} className="h-full w-full object-cover" />
                      {!activeSource.identityId && sourceThumbs.length > 1 && (
                        <button
                          type="button"
                          onClick={() => removeSourcePhotoAt(idx)}
                          className="absolute top-0.5 right-0.5 rounded-full bg-black/75 p-0.5 text-slate-300 hover:text-rose-400 opacity-0 group-hover:opacity-100 transition"
                          title="移除此张参考图"
                        >
                          <X className="h-3 w-3" />
                        </button>
                      )}
                    </div>
                  ))}

                  {!activeSource.identityId && sourceThumbs.length < 5 && (
                    <button
                      type="button"
                      disabled={uploadSourcesMut.isPending}
                      onClick={() => appendSourceInputRef.current?.click()}
                      className="h-14 w-14 rounded-lg border border-dashed border-slate-700 bg-slate-900 hover:border-indigo-400 text-slate-400 hover:text-indigo-300 flex flex-col items-center justify-center gap-0.5 text-[10px] transition"
                      title="补充同一人的其他角度照片（最多 5 张）"
                    >
                      {uploadSourcesMut.isPending ? (
                        <Loader2 className="h-3.5 w-3.5 animate-spin" />
                      ) : (
                        <>
                          <Plus className="h-3.5 w-3.5" />
                          <span>补角度</span>
                        </>
                      )}
                    </button>
                  )}
                </div>
              </div>

              {!activeSource.identityId && (
                <div className="flex items-center gap-2">
                  <input
                    type="text"
                    value={saveName}
                    onChange={(e) => setSaveName(e.target.value)}
                    placeholder="输入人物名称保存这组多角度特征"
                    className="flex-1 rounded-lg border border-slate-800 bg-slate-900 px-2.5 py-1.5 text-xs text-slate-200 focus:border-indigo-500 focus:outline-none"
                  />
                  <button
                    type="button"
                    disabled={saveAsIdentityMut.isPending || savedToast}
                    onClick={() => saveAsIdentityMut.mutate()}
                    className="inline-flex items-center gap-1 rounded-lg bg-slate-800 px-2.5 py-1.5 text-xs text-slate-200 hover:bg-slate-700 disabled:opacity-60"
                  >
                    {savedToast ? (
                      <>
                        <Check className="h-3.5 w-3.5 text-emerald-400" />
                        已存库
                      </>
                    ) : (
                      <>
                        <BookmarkPlus className="h-3.5 w-3.5 text-indigo-400" />
                        存为人物
                      </>
                    )}
                  </button>
                </div>
              )}
            </div>
          )}
        </section>

        {/* Step 2: Face Mapping Summary */}
        <section className="rounded-2xl border border-slate-800/90 bg-[#0c121e] p-4 space-y-3">
          <div className="flex items-center justify-between">
            <h2 className="text-sm font-semibold text-slate-100 flex items-center gap-2">
              <span className="flex h-5 w-5 items-center justify-center rounded-full bg-indigo-500/20 text-xs font-bold text-indigo-300">
                2
              </span>
              目标人脸映射关系
            </h2>
            {targetAsset && (
              <span className="text-[11px] text-slate-400">
                检测到 {targetAsset.detected_faces.length} 张脸
              </span>
            )}
          </div>

          {!targetAsset ? (
            <p className="text-xs text-slate-500 leading-relaxed">
              在右侧上传目标底图 B 后自动框出所有人脸，支持单人秒换或多人合照分别指定替换对象。
            </p>
          ) : targetAsset.detected_faces.length === 0 ? (
            <div className="rounded-xl border border-amber-500/30 bg-amber-500/10 p-3 text-xs text-amber-200">
              前置检测未框出正脸，提交后将由 3060 深度检测模型复检第 #1 张脸。
            </div>
          ) : (
            <div className="space-y-2">
              {targetAsset.detected_faces.map((f) => {
                const bound = bindings[f.face_index];
                const isSelected = activeFaceIndex === f.face_index;
                return (
                  <div
                    key={f.id}
                    onClick={() => setActiveFaceIndex(f.face_index)}
                    className={`cursor-pointer flex items-center justify-between rounded-xl border px-3 py-2 text-xs transition ${
                      isSelected
                        ? 'border-indigo-500/60 bg-indigo-500/10'
                        : 'border-slate-800 bg-slate-900/60 hover:border-slate-700'
                    }`}
                  >
                    <div className="flex items-center gap-2 min-w-0">
                      <span className="rounded bg-slate-800 px-1.5 py-0.5 font-semibold text-slate-200">
                        底图 #{f.face_index + 1}
                      </span>
                      {bound ? (
                        <span className="truncate text-emerald-300 font-medium">
                          ← {bound.label}
                        </span>
                      ) : (
                        <span className="text-slate-500">保持原脸不换</span>
                      )}
                    </div>

                    <div className="flex items-center gap-1.5 shrink-0">
                      {activeSource && (
                        <button
                          type="button"
                          onClick={(e) => {
                            e.stopPropagation();
                            bindFace(f.face_index, activeSource);
                          }}
                          className="rounded-md bg-indigo-600/25 px-2 py-0.5 text-[11px] text-indigo-200 hover:bg-indigo-600 hover:text-white"
                        >
                          套用
                        </button>
                      )}
                      {bound && (
                        <button
                          type="button"
                          onClick={(e) => {
                            e.stopPropagation();
                            unbindFace(f.face_index);
                          }}
                          className="p-1 text-slate-500 hover:text-rose-400"
                          title="清除该脸绑定"
                        >
                          <Trash2 className="h-3.5 w-3.5" />
                        </button>
                      )}
                    </div>
                  </div>
                );
              })}
            </div>
          )}
        </section>

        {/* Step 3: Unified V2.3 Seamless Swap + Collapsible Fine-Tuning */}
        <section className="rounded-2xl border border-slate-800/90 bg-[#0c121e] p-4 space-y-3.5">
          <div className="flex items-center justify-between gap-2">
            <h2 className="text-sm font-semibold text-slate-100 flex items-center gap-2">
              <span className="flex h-5 w-5 items-center justify-center rounded-full bg-indigo-500/20 text-xs font-bold text-indigo-300">
                3
              </span>
              开始无痕换脸
            </h2>
            <span className="inline-flex items-center gap-1 rounded-md border border-emerald-500/30 bg-emerald-500/15 px-2 py-0.5 text-[10px] font-medium text-emerald-300">
              <ShieldCheck className="h-3 w-3" />
              V2.3 金字塔引擎
            </span>
          </div>

          <div className="rounded-xl border border-emerald-500/20 bg-emerald-500/5 px-3 py-2 text-[11px] text-slate-300 leading-relaxed">
            已内置拉普拉斯多频段防画皮融合、Auto 姿态路由、LAB 光影对齐与碎发/镜框保护，开箱即用无需调参。
          </div>

          <button
            type="button"
            onClick={() => setShowAdvanced((v) => !v)}
            className="w-full flex items-center justify-between rounded-xl border border-slate-800 bg-slate-900/60 px-3 py-2 text-xs text-slate-300 hover:border-slate-700 hover:text-slate-100 transition cursor-pointer"
          >
            <span className="inline-flex items-center gap-1.5">
              <SlidersHorizontal className="h-3.5 w-3.5 text-indigo-400" />
              高级微调与算力通道（可选）
            </span>
            <ChevronDown
              className={`h-3.5 w-3.5 text-slate-400 transition-transform ${
                showAdvanced ? 'rotate-180' : ''
              }`}
            />
          </button>

          {showAdvanced && (
            <div className="space-y-3.5 rounded-xl border border-slate-800/90 bg-slate-900/50 p-3">
              <div className="space-y-1">
                <label className="block text-[11px] text-slate-300">换脸核心骨干</label>
                <select
                  value={swapperModel}
                  onChange={(e) => setSwapperModel(e.target.value as HyperSwapModelChoice)}
                  className="w-full rounded-lg border border-slate-800 bg-slate-900 px-2.5 py-1.5 text-xs text-slate-100 focus:border-indigo-500 focus:outline-none"
                >
                  <option value="auto">
                    Auto 智能姿态路由 · 正脸自然 InSwapper + 大侧脸 HyperSwap 1A（推荐）
                  </option>
                  <option value="inswapper_128.onnx">强制 InSwapper · 东亚自然松弛神态</option>
                  <option value="hyperswap_1a_256.onnx">
                    强制 HyperSwap 1A · 原生256大角度稳健
                  </option>
                  <option value="hyperswap_1c_256.onnx">强制 HyperSwap 1C · 高锐度立体骨相</option>
                </select>
              </div>

              <div>
                <div className="flex justify-between text-xs text-slate-300 mb-1">
                  <span>身份特征推力（0.50 最自然松弛，调高更强硬去底图脸）</span>
                  <span className="text-emerald-300 font-mono">{likenessBoost.toFixed(2)}</span>
                </div>
                <input
                  type="range"
                  min={0.45}
                  max={0.85}
                  step={0.02}
                  value={likenessBoost}
                  onChange={(e) => setLikenessBoost(Number(e.target.value))}
                  className="w-full accent-emerald-500"
                />
              </div>

              <div>
                <div className="flex justify-between text-xs text-slate-300 mb-1">
                  <span>LAB 环境色温与肤色融合度</span>
                  <span className="text-emerald-300 font-mono">
                    {colorMatchStrength.toFixed(2)}
                  </span>
                </div>
                <input
                  type="range"
                  min={0.0}
                  max={1.0}
                  step={0.05}
                  value={colorMatchStrength}
                  onChange={(e) => setColorMatchStrength(Number(e.target.value))}
                  className="w-full accent-emerald-500"
                />
              </div>

              <label className="flex items-center justify-between gap-2 pt-0.5 cursor-pointer">
                <span className="text-xs text-slate-300">
                  XSeg + BiSeNet 保护刘海 / 碎发 / 眼镜框不穿帮
                </span>
                <input
                  type="checkbox"
                  checked={occlusionProtect}
                  onChange={(e) => setOcclusionProtect(e.target.checked)}
                  className="h-4 w-4 accent-emerald-500 rounded"
                />
              </label>

              <div className="space-y-1.5 pt-2 border-t border-slate-800/80">
                <label className="block text-xs text-slate-400">面部细节超分模型</label>
                <select
                  value={restoreModel}
                  onChange={(e) => setRestoreModel(e.target.value as RestoreModelChoice)}
                  className="w-full rounded-xl border border-slate-800 bg-slate-900 px-3 py-2 text-xs text-slate-100 focus:border-indigo-500 focus:outline-none"
                >
                  <option value="GPEN-BFR-512.onnx">
                    GPEN-BFR-512 忠实原貌超分（首选，自适应镜头清晰度）
                  </option>
                  <option value="codeformer-v0.1.0.pth">CodeFormer 高保真修复 (权重 0.80)</option>
                  <option value="GFPGANv1.4.pth">GFPGAN v1.4 五官锐化修复</option>
                  <option value="none">关闭面部超分</option>
                </select>
              </div>

              {restoreModel !== 'none' && (
                <div className="space-y-3 pt-1">
                  <div>
                    <div className="flex justify-between text-xs text-slate-400 mb-1">
                      <span>超分融合可见度上限</span>
                      <span className="text-slate-200 font-mono">
                        {restoreVisibility.toFixed(2)}
                      </span>
                    </div>
                    <input
                      type="range"
                      min={0.1}
                      max={1.0}
                      step={0.05}
                      value={restoreVisibility}
                      onChange={(e) => setRestoreVisibility(Number(e.target.value))}
                      className="w-full accent-indigo-500"
                    />
                  </div>

                  {restoreModel === 'codeformer-v0.1.0.pth' && (
                    <div>
                      <div className="flex justify-between text-xs text-slate-400 mb-1">
                        <span>CodeFormer 保真权重 (建议 &ge; 0.75 防网红脸)</span>
                        <span className="text-slate-200 font-mono">
                          {codeformerWeight.toFixed(2)}
                        </span>
                      </div>
                      <input
                        type="range"
                        min={0.0}
                        max={1.0}
                        step={0.05}
                        value={codeformerWeight}
                        onChange={(e) => setCodeformerWeight(Number(e.target.value))}
                        className="w-full accent-indigo-500"
                      />
                    </div>
                  )}
                </div>
              )}

              <div className="space-y-1.5 pt-2 border-t border-slate-800/80">
                <label className="block text-xs text-slate-400">执行算力通道</label>
                <select
                  value={provider}
                  onChange={(e) => setProvider(e.target.value as ProviderChoice)}
                  className="w-full rounded-xl border border-slate-800 bg-slate-900 px-3 py-2 text-xs text-slate-100 focus:border-indigo-500 focus:outline-none"
                >
                  <option value="auto">自动调度（局域网 3060 GPU）</option>
                  <option value="lan_comfyui">强制使用局域网 3060 ComfyUI</option>
                  <option value="local_mock">本地 Mock 演示引擎（无卡链路调试）</option>
                </select>
              </div>
            </div>
          )}

          <button
            type="button"
            disabled={!targetAsset || (boundCount === 0 && !activeSource) || isRunning}
            onClick={() => submitJobMut.mutate()}
            className="w-full inline-flex items-center justify-center gap-2 rounded-xl bg-gradient-to-r from-indigo-600 to-violet-600 px-4 py-3 text-sm font-semibold text-white shadow-lg shadow-indigo-500/20 hover:from-indigo-500 hover:to-violet-500 disabled:opacity-45 transition cursor-pointer"
          >
            {isRunning ? (
              <>
                <Loader2 className="h-4 w-4 animate-spin" />
                正在生成 ({currentTask?.progress ?? 0}%)...
              </>
            ) : (
              <>
                <Wand2 className="h-4 w-4" />
                立即开始无痕换脸
              </>
            )}
          </button>
        </section>

        {errorBanner && (
          <div className="rounded-xl border border-rose-500/40 bg-rose-500/10 p-3.5 flex items-start gap-2.5 text-xs text-rose-200">
            <AlertCircle className="h-4 w-4 text-rose-400 shrink-0 mt-0.5" />
            <div className="leading-relaxed">{errorBanner}</div>
          </div>
        )}
      </div>

      {/* Right Main Canvas & Result Compare Stage */}
      <div className="lg:col-span-8 space-y-5">
        <div className="rounded-2xl border border-slate-800/90 bg-[#0c121e] p-5 min-h-[540px] flex flex-col">
          <div className="flex flex-wrap items-center justify-between gap-3 pb-4 border-b border-slate-800/80">
            <div className="flex items-center gap-2">
              <button
                type="button"
                onClick={() => setStageTab('canvas')}
                className={`rounded-lg px-3 py-1.5 text-xs font-medium transition ${
                  stageTab === 'canvas'
                    ? 'bg-slate-800 text-white'
                    : 'text-slate-400 hover:text-slate-200'
                }`}
              >
                目标底图与人脸框选 (Target B)
              </button>
              {compareAfterUrl && (
                <button
                  type="button"
                  onClick={() => setStageTab('compare')}
                  className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-medium transition ${
                    stageTab === 'compare'
                      ? 'bg-indigo-600 text-white'
                      : 'text-indigo-300 hover:bg-indigo-500/15'
                  }`}
                >
                  <Sparkles className="h-3.5 w-3.5" />
                  换脸效果对比
                </button>
              )}
            </div>

            <div className="flex items-center gap-2">
              <input
                ref={targetInputRef}
                type="file"
                accept="image/*"
                className="hidden"
                onChange={(e) => {
                  const f = e.target.files?.[0];
                  if (f) uploadTargetMut.mutate(f);
                  e.target.value = '';
                }}
              />
              <button
                type="button"
                onClick={() => setGallerySlot('target')}
                className="inline-flex items-center gap-1.5 rounded-xl border border-emerald-500/30 bg-emerald-500/10 px-3 py-1.5 text-xs font-medium text-emerald-300 hover:bg-emerald-500/20 transition cursor-pointer"
              >
                <Library className="h-3.5 w-3.5" />
                免版权模板库
              </button>
              <button
                type="button"
                disabled={uploadTargetMut.isPending}
                onClick={() => targetInputRef.current?.click()}
                className="inline-flex items-center gap-1.5 rounded-xl border border-slate-700 bg-slate-800/80 px-3 py-1.5 text-xs font-medium text-slate-200 hover:bg-slate-800 transition cursor-pointer"
              >
                {uploadTargetMut.isPending ? (
                  <Loader2 className="h-3.5 w-3.5 animate-spin" />
                ) : (
                  <ImagePlus className="h-3.5 w-3.5 text-indigo-400" />
                )}
                {targetAsset ? '本地更换底图' : '本地上传底图'}
              </button>
            </div>
          </div>

          <div className="relative flex-1 flex items-center justify-center py-6">
            {!targetAsset && !compareAfterUrl ? (
              <div className="w-full max-w-lg flex flex-col items-center gap-3">
                <button
                  type="button"
                  onClick={() => targetInputRef.current?.click()}
                  className="w-full rounded-2xl border-2 border-dashed border-slate-800 bg-slate-900/30 py-16 px-8 flex flex-col items-center gap-3 text-slate-400 hover:border-indigo-500/50 hover:text-slate-200 transition cursor-pointer"
                >
                  <div className="h-12 w-12 rounded-2xl bg-indigo-500/15 border border-indigo-500/30 flex items-center justify-center text-indigo-400">
                    <ImagePlus className="h-6 w-6" />
                  </div>
                  <div className="text-sm font-medium text-slate-200">
                    点击从本地上传目标底图 (Target B)
                  </div>
                  <p className="text-xs text-slate-500 text-center leading-relaxed">
                    保留 B 图的姿势、发型、眼镜与环境光影，内置 V2.3 拉普拉斯金字塔防画皮引擎自动贴合肤色、清晰度与五官神韵。
                  </p>
                </button>
                <button
                  type="button"
                  onClick={() => setGallerySlot('target')}
                  className="inline-flex items-center gap-2 rounded-xl border border-emerald-500/30 bg-emerald-500/10 px-4 py-2 text-xs font-medium text-emerald-300 hover:bg-emerald-500/20 transition cursor-pointer"
                >
                  <Library className="h-4 w-4" />
                  或从免版权穿搭 / 场景模板库直接挑选底图
                </button>
              </div>
            ) : stageTab === 'compare' && compareAfterUrl && compareBeforeUrl ? (
              <div className="w-full">
                <BeforeAfterSlider
                  beforeUrl={compareBeforeUrl}
                  afterUrl={compareAfterUrl}
                  downloadName={`swap_${currentTask?.id.slice(0, 8) || 'result'}.png`}
                />
              </div>
            ) : (
              targetAsset && (
                <TargetFaceCanvas
                  imageUrl={targetAsset.url}
                  detectedFaces={targetAsset.detected_faces}
                  activeFaceIndex={activeFaceIndex}
                  bindings={bindings}
                  onSelectFaceIndex={(idx) => {
                    setActiveFaceIndex(idx);
                    if (activeSource && !bindings[idx]) {
                      bindFace(idx, activeSource);
                    }
                  }}
                />
              )
            )}

            {/* Live SSE Execution Overlay */}
            {isRunning && (
              <div className="absolute inset-0 rounded-xl bg-slate-950/75 backdrop-blur-xs flex flex-col items-center justify-center gap-4 p-6">
                <Loader2 className="h-9 w-9 animate-spin text-indigo-400" />
                <div className="text-sm font-medium text-white">
                  {currentTask?.stage_message || '正在提交换脸任务...'}
                </div>
                <div className="w-64 h-2 rounded-full bg-slate-800 overflow-hidden">
                  <div
                    className="h-full bg-gradient-to-r from-indigo-500 to-emerald-400 transition-all duration-300"
                    style={{ width: `${Math.max(8, currentTask?.progress ?? 8)}%` }}
                  />
                </div>
              </div>
            )}
          </div>
        </div>

        {/* Recent Outputs Strip */}
        {recentTasks.filter((t) => t.status === 'succeeded' && t.result_url).length > 0 && (
          <div className="rounded-2xl border border-slate-800/90 bg-[#0c121e] p-4">
            <div className="text-xs font-semibold uppercase tracking-wider text-slate-400 mb-3">
              最近换脸产物
            </div>
            <div className="flex gap-3 overflow-x-auto pb-1">
              {recentTasks
                .filter((t) => t.status === 'succeeded' && t.result_url)
                .map((t) => (
                  <button
                    key={t.id}
                    type="button"
                    onClick={() => inspectHistoricalTask(t)}
                    className={`group relative h-20 w-20 shrink-0 rounded-xl overflow-hidden border transition ${
                      currentTask?.id === t.id
                        ? 'border-indigo-400 ring-2 ring-indigo-500/30'
                        : 'border-slate-800 hover:border-slate-600'
                    }`}
                  >
                    <img
                      src={t.result_url ?? ''}
                      alt="recent swap"
                      className="h-full w-full object-cover group-hover:scale-105 transition"
                    />
                  </button>
                ))}
            </div>
          </div>
        )}
      </div>

      {gallerySlot !== null && (
        <StockGalleryModal
          key={gallerySlot}
          slot={gallerySlot}
          onClose={() => setGallerySlot(null)}
          onImported={handleGalleryImported}
        />
      )}
    </div>
  );
}
