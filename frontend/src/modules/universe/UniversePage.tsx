import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  AlertCircle,
  Captions,
  Clapperboard,
  Dices,
  Download,
  Film,
  Library,
  Loader2,
  PenTool,
  Plus,
  RefreshCw,
  Rocket,
  Sparkles,
  Upload,
  Users,
  X,
} from 'lucide-react';
import { useEffect, useRef, useState } from 'react';
import { studioApi, subscribeTaskSSE } from '../../api/client';
import type { AspectChoice, MediaAsset, UniverseTheme } from '../../api/types';
import { usePlatformUIStore } from '../../platform/store';
import StockGalleryModal, { type GalleryTargetSlot } from '../face-swap/StockGalleryModal';
import { useFaceSwapStore } from '../face-swap/store';
import { useUniverseStore } from './store';

const BRAIN_HOLE_CHIPS = [
  '穿米其林主厨服在火爆后厨霸气颠勺',
  '穿F1红牛车队赛车服在维修区抱头盔',
  '戛纳电影节红毯巨星回头闪光灯聚焦',
  '穿摇滚皮衣在万人演唱会聚光灯下弹电吉他',
  '加勒比海盗船长站在暴风雨木船甲板掌舵',
  '穿汉服在长安大唐不夜城万千花灯下回眸',
];

export default function UniversePage() {
  const qc = useQueryClient();
  const { setIdentitiesModalOpen } = usePlatformUIStore();

  // Share the active person selection seamlessly with Face Swap & Identities!
  const { activeSource, addSourceAssets, removeSourcePhotoAt } = useFaceSwapStore();

  const {
    mode,
    selectedThemeId,
    customPrompt,
    genderStyle,
    aspectRatio,
    cinemaLetterbox,
    enableSubtitle,
    customSubtitleZh,
    currentTask,
    setMode,
    selectTheme,
    setCustomPrompt,
    setGenderStyle,
    setAspectRatio,
    setCinemaLetterbox,
    setEnableSubtitle,
    setCustomSubtitleZh,
    setCurrentTask,
  } = useUniverseStore();

  const sourceInputRef = useRef<HTMLInputElement | null>(null);
  const appendInputRef = useRef<HTMLInputElement | null>(null);
  const sseCleanupRef = useRef<(() => void) | null>(null);

  const [gallerySlot, setGallerySlot] = useState<GalleryTargetSlot | null>(null);
  const [errorBanner, setErrorBanner] = useState<string | null>(null);

  useEffect(() => {
    return () => {
      sseCleanupRef.current?.();
    };
  }, []);

  const { data: themes = [] } = useQuery({
    queryKey: ['universe-themes'],
    queryFn: studioApi.listUniverseThemes,
    staleTime: 10 * 60 * 1000,
  });

  const { data: recentTasks = [] } = useQuery({
    queryKey: ['universe-recent-tasks'],
    queryFn: () => studioApi.listTasks('universe', 12),
  });

  const uploadSourcesMut = useMutation({
    mutationFn: async ({ files, append }: { files: File[]; append: boolean }) => {
      const uploaded: MediaAsset[] = [];
      for (const f of files.slice(0, 5)) {
        uploaded.push(await studioApi.uploadMedia(f, true));
      }
      return { uploaded, append };
    },
    onSuccess: ({ uploaded, append }) => {
      setErrorBanner(null);
      addSourceAssets(uploaded, append);
    },
    onError: (e: Error) => setErrorBanner(e.message),
  });

  const handleGalleryImported = (
    asset: MediaAsset,
    displayTitle: string,
    slot: GalleryTargetSlot,
    gender?: string,
  ) => {
    setErrorBanner(null);
    const append = slot === 'source_append';
    const namedAsset: MediaAsset = { ...asset, filename: `${displayTitle}.jpg` };
    if (gender === 'male' || gender === 'female') {
      setGenderStyle(gender);
    }
    addSourceAssets([namedAsset], append);
  };

  const bindTaskSSE = (task: Awaited<ReturnType<typeof studioApi.submitUniverseJob>>) => {
    setErrorBanner(null);
    setCurrentTask(task);
    sseCleanupRef.current?.();
    sseCleanupRef.current = subscribeTaskSSE(
      task.id,
      async (updated) => {
        setCurrentTask(updated);
        if (updated.status === 'succeeded') {
          await qc.invalidateQueries({ queryKey: ['universe-recent-tasks'] });
          await qc.invalidateQueries({ queryKey: ['tasks-history'] });
        } else if (updated.status === 'failed') {
          setErrorBanner(updated.error_message || '平行宇宙生成失败');
          await qc.invalidateQueries({ queryKey: ['universe-recent-tasks'] });
        }
      },
      async () => {
        try {
          const latest = await studioApi.getTask(task.id);
          setCurrentTask(latest);
        } catch {
          // ignore
        }
      },
    );
  };

  const launchUniverseMut = useMutation({
    mutationFn: async (override?: {
      themeId?: string;
      aspect?: AspectChoice;
      forcePresetMode?: boolean;
    }) => {
      if (!activeSource) {
        throw new Error('请先选择一位主角，或直接点击「🎲 全随机盲盒」同时随机人物与片场');
      }
      const useCustom = !override?.forcePresetMode && mode === 'custom';
      if (useCustom && !customPrompt.trim()) {
        throw new Error('请输入你想穿越的场景脑洞，或切回 10 大主题卡池');
      }

      const targetThemeId = override?.themeId ?? selectedThemeId;
      const targetAspect = override?.aspect ?? aspectRatio;

      return studioApi.submitUniverseJob({
        theme_id: targetThemeId,
        custom_prompt: useCustom ? customPrompt.trim() : '',
        gender_style: genderStyle,
        aspect_ratio: targetAspect,
        identity_id: activeSource.identityId,
        source_asset_id: activeSource.sourceAssetId,
        source_asset_ids: activeSource.sourceAssetIds,
        cinema_letterbox: cinemaLetterbox,
        enable_subtitle: enableSubtitle,
        custom_subtitle_zh: customSubtitleZh.trim(),
      });
    },
    onSuccess: bindTaskSSE,
    onError: (e: Error) => setErrorBanner(e.message),
  });

  const randomGachaMut = useMutation({
    mutationFn: async () => {
      const [allPresets, allThemes] = await Promise.all([
        qc.ensureQueryData({
          queryKey: ['gallery-presets'],
          queryFn: studioApi.listGalleryPresets,
        }),
        themes.length > 0
          ? Promise.resolve(themes)
          : qc.ensureQueryData({
              queryKey: ['universe-themes'],
              queryFn: studioApi.listUniverseThemes,
            }),
      ]);

      const celebPool = allPresets.filter((p) => p.role === 'source');
      if (celebPool.length === 0 || allThemes.length === 0) {
        throw new Error('内置名人卡池或平行宇宙主题尚未就绪');
      }

      const filteredCelebs =
        celebPool.length > 1 && activeSource
          ? celebPool.filter((c) => c.title !== activeSource.label)
          : celebPool;
      const pickedCeleb =
        filteredCelebs[Math.floor(Math.random() * filteredCelebs.length)] ?? celebPool[0];

      const filteredThemes =
        allThemes.length > 1
          ? allThemes.filter((t) => t.id !== selectedThemeId)
          : allThemes;
      const pickedTheme: UniverseTheme =
        filteredThemes[Math.floor(Math.random() * filteredThemes.length)] ?? allThemes[0];

      const nextGender = pickedCeleb.gender === 'female' ? 'female' : 'male';

      const asset = await studioApi.importGalleryPreset(pickedCeleb.id);
      const namedAsset: MediaAsset = { ...asset, filename: `${pickedCeleb.title}.jpg` };
      addSourceAssets([namedAsset], false);
      setGenderStyle(nextGender);
      selectTheme(pickedTheme.id, pickedTheme.default_aspect);
      setCustomSubtitleZh('');

      return studioApi.submitUniverseJob({
        theme_id: pickedTheme.id,
        custom_prompt: '',
        gender_style: nextGender,
        aspect_ratio: pickedTheme.default_aspect,
        source_asset_id: asset.id,
        source_asset_ids: [asset.id],
        cinema_letterbox: cinemaLetterbox,
        enable_subtitle: enableSubtitle,
        custom_subtitle_zh: '',
      });
    },
    onSuccess: bindTaskSSE,
    onError: (e: Error) => setErrorBanner(e.message),
  });

  const handleRandomGacha = () => {
    randomGachaMut.mutate();
  };

  const isRunning =
    launchUniverseMut.isPending ||
    randomGachaMut.isPending ||
    currentTask?.status === 'queued' ||
    currentTask?.status === 'running';

  const sourceThumbs = activeSource
    ? activeSource.thumbUrls ?? [activeSource.thumbUrl]
    : [];
  const activeTheme = themes.find((t) => t.id === selectedThemeId) ?? themes[0];
  const resultUrl = currentTask?.result_url || '';

  return (
    <div className="max-w-[1460px] mx-auto p-6 grid grid-cols-1 lg:grid-cols-12 gap-6">
      {/* Left Director & Gacha Console */}
      <div className="lg:col-span-5 space-y-5">
        {/* Step 1: Protagonist Face + Costume Body Fit */}
        <section className="rounded-2xl border border-slate-800/90 bg-[#0c121e] p-4 space-y-3.5">
          <div className="flex items-center justify-between gap-2">
            <h2 className="text-sm font-semibold text-slate-100 flex items-center gap-2">
              <span className="flex h-5 w-5 items-center justify-center rounded-full bg-violet-500/20 text-xs font-bold text-violet-300">
                1
              </span>
              锁定穿越主角（无需找底图）
            </h2>
            <div className="flex items-center gap-1.5">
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
            ref={appendInputRef}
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
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
              <button
                type="button"
                disabled={uploadSourcesMut.isPending}
                onClick={() => sourceInputRef.current?.click()}
                className="rounded-xl border border-dashed border-slate-700 bg-slate-900/50 p-4 flex flex-col items-center justify-center gap-1.5 text-slate-300 hover:border-indigo-500/60 transition cursor-pointer"
              >
                {uploadSourcesMut.isPending ? (
                  <Loader2 className="h-5 w-5 animate-spin text-indigo-400" />
                ) : (
                  <Upload className="h-5 w-5 text-indigo-400" />
                )}
                <span className="text-xs font-medium">本地上传主角脸</span>
                <span className="text-[10px] text-slate-500">支持 1~5 张多角度融合</span>
              </button>

              <button
                type="button"
                onClick={() => setGallerySlot('source')}
                className="rounded-xl border border-dashed border-amber-500/40 bg-amber-500/5 p-4 flex flex-col items-center justify-center gap-1.5 text-amber-200 hover:bg-amber-500/15 transition cursor-pointer"
              >
                <Library className="h-5 w-5 text-amber-400" />
                <span className="text-xs font-medium">挑热梗名人直接开玩</span>
                <span className="text-[10px] text-amber-300/80">甲亢哥 / 马斯克 / 特朗普 / 老黄等</span>
              </button>
            </div>
          ) : (
            <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-3 flex items-center justify-between gap-3">
              <div className="flex items-center gap-2.5 min-w-0">
                <div className="flex items-center gap-1.5">
                  {sourceThumbs.map((url, idx) => (
                    <div
                      key={`${url}_${idx}`}
                      className="relative h-12 w-12 rounded-lg overflow-hidden border border-slate-700 group shrink-0"
                    >
                      <img src={url} alt="actor" className="h-full w-full object-cover" />
                      {!activeSource.identityId && sourceThumbs.length > 1 && (
                        <button
                          type="button"
                          onClick={() => removeSourcePhotoAt(idx)}
                          className="absolute top-0.5 right-0.5 rounded-full bg-black/75 p-0.5 text-slate-300 hover:text-rose-400 opacity-0 group-hover:opacity-100"
                        >
                          <X className="h-2.5 w-2.5" />
                        </button>
                      )}
                    </div>
                  ))}
                  {!activeSource.identityId && sourceThumbs.length < 5 && (
                    <button
                      type="button"
                      onClick={() => appendInputRef.current?.click()}
                      className="h-12 w-10 rounded-lg border border-dashed border-slate-700 bg-slate-900 hover:border-indigo-400 text-slate-400 hover:text-indigo-300 flex items-center justify-center"
                      title="补充多角度照片"
                    >
                      <Plus className="h-3.5 w-3.5" />
                    </button>
                  )}
                </div>
                <div className="min-w-0">
                  <div className="text-xs font-semibold text-slate-100 truncate">
                    {activeSource.label}
                  </div>
                  <div className="text-[10px] text-emerald-400 mt-0.5">主角特征已就绪</div>
                </div>
              </div>

              <button
                type="button"
                onClick={() => sourceInputRef.current?.click()}
                className="rounded-lg border border-slate-700 bg-slate-800 px-2.5 py-1 text-xs text-slate-200 hover:bg-slate-700 shrink-0 cursor-pointer"
              >
                换人
              </button>
            </div>
          )}

          {/* Gender Costume Toggle */}
          <div className="flex items-center justify-between gap-2 pt-0.5">
            <span className="text-xs text-slate-400">平行宇宙角色身形与戏服：</span>
            <div className="inline-flex rounded-xl border border-slate-800 bg-slate-950 p-0.5">
              <button
                type="button"
                onClick={() => setGenderStyle('female')}
                className={`rounded-lg px-3 py-1 text-xs font-medium transition cursor-pointer ${
                  genderStyle === 'female'
                    ? 'bg-pink-500/20 text-pink-200 border border-pink-500/40'
                    : 'text-slate-400 hover:text-slate-200 border border-transparent'
                }`}
              >
                👩 女主造型
              </button>
              <button
                type="button"
                onClick={() => setGenderStyle('male')}
                className={`rounded-lg px-3 py-1 text-xs font-medium transition cursor-pointer ${
                  genderStyle === 'male'
                    ? 'bg-sky-500/20 text-sky-200 border border-sky-500/40'
                    : 'text-slate-400 hover:text-slate-200 border border-transparent'
                }`}
              >
                👨 男主造型
              </button>
            </div>
          </div>
        </section>

        {/* Step 2: 10 Parallel Universe Cards + Free Brain-Hole Tab */}
        <section className="rounded-2xl border border-slate-800/90 bg-[#0c121e] p-4 space-y-3.5">
          <div className="flex items-center justify-between gap-2">
            <h2 className="text-sm font-semibold text-slate-100 flex items-center gap-2">
              <span className="flex h-5 w-5 items-center justify-center rounded-full bg-violet-500/20 text-xs font-bold text-violet-300">
                2
              </span>
              选择平行宇宙片场
            </h2>

            <div className="inline-flex rounded-xl border border-slate-800 bg-slate-950 p-0.5">
              <button
                type="button"
                onClick={() => setMode('preset')}
                className={`inline-flex items-center gap-1 rounded-lg px-2.5 py-1 text-xs font-medium transition cursor-pointer ${
                  mode === 'preset'
                    ? 'bg-violet-500/25 text-violet-200 border border-violet-500/40'
                    : 'text-slate-400 hover:text-slate-200 border border-transparent'
                }`}
              >
                <Film className="h-3 w-3" />
                10大宇宙卡池
              </button>
              <button
                type="button"
                onClick={() => setMode('custom')}
                className={`inline-flex items-center gap-1 rounded-lg px-2.5 py-1 text-xs font-medium transition cursor-pointer ${
                  mode === 'custom'
                    ? 'bg-amber-500/25 text-amber-200 border border-amber-500/40'
                    : 'text-slate-400 hover:text-slate-200 border border-transparent'
                }`}
              >
                <PenTool className="h-3 w-3" />
                自由脑洞导演
              </button>
            </div>
          </div>

          {mode === 'preset' ? (
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5 max-h-[340px] overflow-y-auto pr-1">
              {themes.map((t) => {
                const selected = t.id === selectedThemeId;
                return (
                  <button
                    key={t.id}
                    type="button"
                    onClick={() => selectTheme(t.id, t.default_aspect)}
                    className={`rounded-xl border p-3 text-left transition cursor-pointer ${
                      selected
                        ? `bg-gradient-to-br ${t.accent} shadow-md`
                        : 'border-slate-800/90 bg-slate-900/50 hover:border-slate-700'
                    }`}
                  >
                    <div className="flex items-center justify-between gap-1.5">
                      <span className="text-xs font-bold text-white truncate">{t.title}</span>
                      <span className="shrink-0 rounded bg-black/45 px-1.5 py-0.5 text-[10px] font-medium text-slate-200 border border-white/10">
                        {t.badge}
                      </span>
                    </div>
                    <p className="mt-1 text-[11px] text-slate-300/85 line-clamp-2 leading-snug">
                      {t.subtitle}
                    </p>
                  </button>
                );
              })}
            </div>
          ) : (
            <div className="space-y-2.5">
              <textarea
                rows={3}
                value={customPrompt}
                onChange={(e) => setCustomPrompt(e.target.value)}
                placeholder="随便写一句你想看主角出现的离谱/帅气场景（如：穿米其林厨师服在火爆后厨颠勺、穿宇航服在便利店买关东煮...）"
                className="w-full rounded-xl border border-slate-800 bg-slate-900/90 p-3 text-xs text-slate-100 focus:border-amber-500/60 focus:outline-none leading-relaxed"
              />
              <div className="flex flex-wrap gap-1.5">
                {BRAIN_HOLE_CHIPS.map((idea) => (
                  <button
                    key={idea}
                    type="button"
                    onClick={() => setCustomPrompt(idea)}
                    className="rounded-lg border border-slate-800 bg-slate-900 px-2.5 py-1 text-[11px] text-slate-300 hover:border-amber-500/40 hover:text-amber-200 transition cursor-pointer"
                  >
                    {idea}
                  </button>
                ))}
              </div>
            </div>
          )}
        </section>

        {/* Step 3: Cinema Letterbox / Bilingual Subtitle & Gacha Trigger */}
        <section className="rounded-2xl border border-slate-800/90 bg-[#0c121e] p-4 space-y-3.5">
          <div className="flex items-center justify-between">
            <span className="text-xs font-medium text-slate-300 flex items-center gap-1.5">
              <Clapperboard className="h-3.5 w-3.5 text-violet-400" />
              画幅与电影感后制
            </span>

            <div className="inline-flex rounded-lg border border-slate-800 bg-slate-950 p-0.5 text-[11px]">
              <button
                type="button"
                onClick={() => setAspectRatio('cinema')}
                className={`rounded-md px-2.5 py-1 transition cursor-pointer ${
                  aspectRatio === 'cinema'
                    ? 'bg-slate-800 text-white font-medium'
                    : 'text-slate-400 hover:text-slate-200'
                }`}
              >
                🎬 电影横屏
              </button>
              <button
                type="button"
                onClick={() => setAspectRatio('portrait')}
                className={`rounded-md px-2.5 py-1 transition cursor-pointer ${
                  aspectRatio === 'portrait'
                    ? 'bg-slate-800 text-white font-medium'
                    : 'text-slate-400 hover:text-slate-200'
                }`}
              >
                📱 杂志竖屏
              </button>
            </div>
          </div>

          <div className="flex items-center gap-4 text-xs text-slate-300">
            <label className="inline-flex items-center gap-2 cursor-pointer">
              <input
                type="checkbox"
                checked={cinemaLetterbox}
                onChange={(e) => setCinemaLetterbox(e.target.checked)}
                className="h-3.5 w-3.5 accent-violet-500 rounded"
              />
              <span>35mm 电影遮幅黑边</span>
            </label>

            <label className="inline-flex items-center gap-2 cursor-pointer">
              <input
                type="checkbox"
                checked={enableSubtitle}
                onChange={(e) => setEnableSubtitle(e.target.checked)}
                className="h-3.5 w-3.5 accent-amber-500 rounded"
              />
              <span className="inline-flex items-center gap-1">
                <Captions className="h-3.5 w-3.5 text-amber-400" />
                压制电影台词字幕
              </span>
            </label>
          </div>

          {enableSubtitle && (
            <input
              type="text"
              value={customSubtitleZh}
              onChange={(e) => setCustomSubtitleZh(e.target.value)}
              placeholder={
                mode === 'preset' && activeTheme?.sample_subtitles?.[0]
                  ? `留空随机经典台词（例：“${activeTheme.sample_subtitles[0].zh}”），或输入自定义台词`
                  : '留空自动配台词，或输入你想压在画面底部的自定义台词'
              }
              className="w-full rounded-xl border border-slate-800 bg-slate-900/80 px-3 py-2 text-xs text-amber-200 placeholder:text-slate-500 focus:border-amber-500/50 focus:outline-none"
            />
          )}

          <div className="grid grid-cols-12 gap-2.5 pt-1">
            <button
              type="button"
              disabled={isRunning}
              onClick={() => launchUniverseMut.mutate(undefined)}
              className="col-span-8 inline-flex items-center justify-center gap-2 rounded-xl bg-gradient-to-r from-violet-600 via-indigo-600 to-fuchsia-600 px-4 py-3 text-sm font-semibold text-white shadow-lg shadow-violet-500/20 hover:brightness-110 disabled:opacity-45 transition cursor-pointer"
            >
              {isRunning ? (
                <>
                  <Loader2 className="h-4 w-4 animate-spin" />
                  穿越渲染中 ({currentTask?.progress ?? 0}%)...
                </>
              ) : (
                <>
                  <Rocket className="h-4 w-4" />
                  立即穿越生成
                </>
              )}
            </button>

            <button
              type="button"
              disabled={isRunning}
              onClick={handleRandomGacha}
              className="col-span-4 inline-flex items-center justify-center gap-1.5 rounded-xl border border-amber-500/40 bg-amber-500/15 px-3 py-3 text-xs font-semibold text-amber-200 hover:bg-amber-500/25 disabled:opacity-45 transition cursor-pointer"
              title="无需选人，同时随机抽取一位热梗名人 + 随机平行宇宙片场直接开拍"
            >
              <Dices className="h-4 w-4 text-amber-300" />
              全随机盲盒
            </button>
          </div>
        </section>

        {errorBanner && (
          <div className="rounded-xl border border-rose-500/40 bg-rose-500/10 p-3.5 flex items-start gap-2.5 text-xs text-rose-200">
            <AlertCircle className="h-4 w-4 text-rose-400 shrink-0 mt-0.5" />
            <div className="leading-relaxed">{errorBanner}</div>
          </div>
        )}
      </div>

      {/* Right Widescreen Cinema Theater & Filmstrip */}
      <div className="lg:col-span-7 space-y-5">
        <div className="rounded-2xl border border-slate-800/90 bg-[#0c121e] p-5 min-h-[560px] flex flex-col">
          <div className="flex flex-wrap items-center justify-between gap-3 pb-4 border-b border-slate-800/80">
            <div className="flex items-center gap-2">
              <Sparkles className="h-4 w-4 text-amber-400" />
              <span className="text-sm font-semibold text-slate-100">
                {currentTask?.output_json?.theme_title
                  ? `平行宇宙成片 ·《${currentTask.output_json.theme_title}》`
                  : '平行宇宙 35mm 放映厅'}
              </span>
              {currentTask?.output_json?.seed && (
                <span className="rounded bg-slate-800/90 px-2 py-0.5 text-[10px] font-mono text-slate-400">
                  Seed #{currentTask.output_json.seed}
                </span>
              )}
            </div>

            {resultUrl && !isRunning && (
              <div className="flex flex-wrap items-center gap-2">
                <button
                  type="button"
                  onClick={handleRandomGacha}
                  className="inline-flex items-center gap-1.5 rounded-xl border border-amber-500/40 bg-amber-500/15 px-3 py-1.5 text-xs font-medium text-amber-200 hover:bg-amber-500/25 transition cursor-pointer"
                >
                  <Dices className="h-3.5 w-3.5 text-amber-300" />
                  再抽全随机盲盒
                </button>
                <button
                  type="button"
                  onClick={() => launchUniverseMut.mutate(undefined)}
                  className="inline-flex items-center gap-1.5 rounded-xl border border-violet-500/40 bg-violet-500/15 px-3 py-1.5 text-xs font-medium text-violet-200 hover:bg-violet-500/25 transition cursor-pointer"
                >
                  <RefreshCw className="h-3.5 w-3.5" />
                  同角色换姿势重拍
                </button>
                <a
                  href={resultUrl}
                  download={`universe_${currentTask?.id.slice(0, 8) || 'shot'}.png`}
                  className="inline-flex items-center gap-1.5 rounded-xl border border-slate-700 bg-slate-800 px-3 py-1.5 text-xs font-medium text-slate-100 hover:bg-slate-700 transition"
                >
                  <Download className="h-3.5 w-3.5 text-emerald-400" />
                  保存剧照
                </a>
              </div>
            )}
          </div>

          <div className="relative flex-1 flex items-center justify-center py-6">
            {!resultUrl && !isRunning ? (
              <div className="max-w-md text-center space-y-4 py-12">
                <div className="mx-auto h-14 w-14 rounded-2xl bg-gradient-to-br from-violet-500/20 to-amber-500/20 border border-violet-500/30 flex items-center justify-center text-amber-300">
                  <Dices className="h-7 w-7" />
                </div>
                <div className="space-y-1.5">
                  <h3 className="text-base font-semibold text-white">
                    告别到处找底图，一键穿越 10 大平行世界
                  </h3>
                  <p className="text-xs text-slate-400 leading-relaxed">
                    3060 实时用电影级大模型为你现拍全新构图、戏服与光影，再串联 V2.3
                    金字塔无痕引擎把主角五官神韵融进胶片颗粒里，每次抽卡都是独一无二的剧照。
                  </p>
                </div>
                <button
                  type="button"
                  onClick={handleRandomGacha}
                  className="inline-flex items-center gap-2 rounded-xl bg-gradient-to-r from-amber-500 to-orange-500 px-5 py-2.5 text-xs font-bold text-slate-950 shadow-lg shadow-amber-500/20 hover:brightness-110 transition cursor-pointer"
                >
                  <Dices className="h-4 w-4" />
                  一键全随机盲盒（随机名人 × 随机平行宇宙）
                </button>
              </div>
            ) : (
              resultUrl && (
                <div className="w-full flex flex-col items-center gap-3">
                  <div className="relative rounded-xl overflow-hidden border border-slate-800 shadow-2xl bg-black max-h-[620px]">
                    <img
                      src={resultUrl}
                      alt="Parallel Universe Shot"
                      className="max-h-[620px] w-auto object-contain mx-auto"
                    />
                  </div>
                </div>
              )
            )}

            {isRunning && (
              <div className="absolute inset-0 rounded-xl bg-slate-950/80 backdrop-blur-xs flex flex-col items-center justify-center gap-4 p-6">
                <Loader2 className="h-10 w-10 animate-spin text-violet-400" />
                <div className="text-sm font-medium text-white text-center">
                  {currentTask?.stage_message || '正在打开平行宇宙虫洞...'}
                </div>
                <div className="w-72 h-2 rounded-full bg-slate-800 overflow-hidden">
                  <div
                    className="h-full bg-gradient-to-r from-violet-500 via-fuchsia-500 to-amber-400 transition-all duration-300"
                    style={{ width: `${Math.max(8, currentTask?.progress ?? 8)}%` }}
                  />
                </div>
                <span className="text-[11px] text-slate-400">
                  3060 正在运行 FLUX.1 Kontext 全人物特征一致性实拍（锁定真实发型与骨相，约 55~75 秒）
                </span>
              </div>
            )}
          </div>
        </div>

        {/* Multiverse Filmstrip */}
        {recentTasks.filter((t) => t.status === 'succeeded' && t.result_url).length > 0 && (
          <div className="rounded-2xl border border-slate-800/90 bg-[#0c121e] p-4">
            <div className="text-xs font-semibold uppercase tracking-wider text-slate-400 mb-3 flex items-center justify-between">
              <span>平行宇宙胶卷收藏夹</span>
              <span className="text-[11px] font-normal text-slate-500">点击缩略图回放</span>
            </div>
            <div className="flex gap-3 overflow-x-auto pb-1">
              {recentTasks
                .filter((t) => t.status === 'succeeded' && t.result_url)
                .map((t) => (
                  <button
                    key={t.id}
                    type="button"
                    onClick={() => setCurrentTask(t)}
                    className={`group relative h-22 w-32 shrink-0 rounded-xl overflow-hidden border transition cursor-pointer ${
                      currentTask?.id === t.id
                        ? 'border-violet-400 ring-2 ring-violet-500/30'
                        : 'border-slate-800 hover:border-slate-600'
                    }`}
                  >
                    <img
                      src={t.result_url ?? ''}
                      alt={t.output_json?.theme_title || 'universe'}
                      className="h-full w-full object-cover group-hover:scale-105 transition"
                    />
                    {t.output_json?.theme_title && (
                      <div className="absolute inset-x-0 bottom-0 bg-gradient-to-t from-black/85 to-transparent px-2 py-1 text-[10px] text-slate-100 truncate text-left">
                        {t.output_json.theme_title}
                      </div>
                    )}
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
