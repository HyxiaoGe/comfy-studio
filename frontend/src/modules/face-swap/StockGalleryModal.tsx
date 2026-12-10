import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  AlertCircle,
  Camera,
  CheckCircle2,
  ChevronLeft,
  ChevronRight,
  Flame,
  Globe,
  Loader2,
  Search,
  ShieldCheck,
  Sparkles,
  Star,
  X,
} from 'lucide-react';
import { useState } from 'react';
import { studioApi } from '../../api/client';
import type { GalleryPresetItem, MediaAsset, OnlineGalleryItem } from '../../api/types';

export type GalleryTargetSlot = 'source' | 'source_append' | 'target';

interface Props {
  slot: GalleryTargetSlot;
  onClose: () => void;
  onImported: (
    asset: MediaAsset,
    displayTitle: string,
    slot: GalleryTargetSlot,
    gender?: string,
  ) => void;
}

const CELEB_QUICK_TAGS = [
  '周星驰',
  '刘亦菲',
  '梁朝伟',
  '周杰伦',
  '梅西',
  '巨石强森',
  '憨豆先生',
  '小唐尼',
  '金凯瑞',
  '爱因斯坦',
];

const SCENE_QUICK_TAGS = [
  '商务西装',
  '街头时尚',
  '微笑人像',
  '咖啡馆日常',
  '欧美女生',
  '欧美男士',
];

export default function StockGalleryModal({ slot, onClose, onImported }: Props) {
  const qc = useQueryClient();
  const isTargetSlot = slot === 'target';
  const defaultCategory: 'celeb' | 'scene' = isTargetSlot ? 'scene' : 'celeb';
  const initialQuery = isTargetSlot ? '街头时尚' : '周星驰';

  const [tab, setTab] = useState<'offline' | 'online'>('offline');
  const [roleFilter, setRoleFilter] = useState<'recommended' | 'all' | 'source' | 'target'>(
    'recommended',
  );
  const [onlineCategory, setOnlineCategory] = useState<'celeb' | 'scene'>(defaultCategory);
  const [searchInput, setSearchInput] = useState(initialQuery);
  const [submittedQuery, setSubmittedQuery] = useState(initialQuery);
  const [page, setPage] = useState(1);
  const [importingId, setImportingId] = useState<string | null>(null);
  const [errMsg, setErrMsg] = useState<string | null>(null);

  const { data: providersData } = useQuery({
    queryKey: ['providers-status'],
    queryFn: studioApi.getProvidersStatus,
  });

  const networkMode = providersData?.network_mode ?? 'lan_only';

  const { data: presets = [], isLoading: loadingPresets } = useQuery({
    queryKey: ['gallery-presets'],
    queryFn: studioApi.listGalleryPresets,
    staleTime: 60 * 1000,
  });

  const {
    data: onlineRes,
    isFetching: loadingOnline,
    error: onlineError,
  } = useQuery({
    queryKey: ['gallery-online', onlineCategory, submittedQuery, page],
    queryFn: () => studioApi.searchOnlineGallery(submittedQuery, page, onlineCategory),
    enabled: tab === 'online' && networkMode === 'online',
    staleTime: 2 * 60 * 1000,
  });

  const switchOnlineMut = useMutation({
    mutationFn: () => studioApi.patchSettings({ network_mode: 'online' }),
    onSuccess: async () => {
      setErrMsg(null);
      await qc.invalidateQueries({ queryKey: ['providers-status'] });
      await qc.invalidateQueries({ queryKey: ['runtime-settings'] });
    },
    onError: (e: Error) => setErrMsg(e.message),
  });

  const importPresetMut = useMutation({
    mutationFn: async (item: GalleryPresetItem) => {
      setImportingId(item.id);
      setErrMsg(null);
      const asset = await studioApi.importGalleryPreset(item.id);
      return { asset, title: item.title, gender: item.gender };
    },
    onSuccess: ({ asset, title, gender }) => {
      setImportingId(null);
      onImported(asset, title, slot, gender);
      onClose();
    },
    onError: (e: Error) => {
      setImportingId(null);
      setErrMsg(e.message);
    },
  });

  const importOnlineMut = useMutation({
    mutationFn: async (item: OnlineGalleryItem) => {
      setImportingId(item.id);
      setErrMsg(null);
      const asset = await studioApi.importOnlineGalleryImage({
        image_url: item.download_url,
        fallback_url: item.fallback_url,
        title: item.creator || item.title,
      });
      return { asset, title: item.creator || item.title };
    },
    onSuccess: ({ asset, title }) => {
      setImportingId(null);
      onImported(asset, title, slot);
      onClose();
    },
    onError: (e: Error) => {
      setImportingId(null);
      setErrMsg(e.message);
    },
  });

  const preferredRole = isTargetSlot ? 'target' : 'source';
  const celebCount = presets.filter((p) => p.role === 'source').length;
  const tplCount = presets.filter((p) => p.role === 'target').length;

  const filteredPresets = presets.filter((p) => {
    if (roleFilter === 'all') return true;
    if (roleFilter === 'recommended') return p.role === preferredRole;
    return p.role === roleFilter;
  });

  const busy = importPresetMut.isPending || importOnlineMut.isPending;

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 backdrop-blur-sm p-4"
      onClick={() => !busy && onClose()}
    >
      <div
        className="w-full max-w-5xl rounded-2xl border border-slate-800 bg-[#0c121e] shadow-2xl flex flex-col max-h-[88vh] overflow-hidden"
        onClick={(e) => e.stopPropagation()}
      >
        {/* Header */}
        <div className="flex items-center justify-between border-b border-slate-800/80 px-6 py-4">
          <div className="flex items-center gap-2.5">
            <div className="h-8 w-8 rounded-xl bg-amber-500/15 border border-amber-500/35 flex items-center justify-center text-amber-400">
              <Flame className="h-4 w-4" />
            </div>
            <div>
              <h2 className="text-base font-semibold text-slate-100">
                {isTargetSlot
                  ? '场景底图与热梗人物图库 (Target B)'
                  : '热梗名人与角色源脸库 (Source A)'}
              </h2>
              <p className="text-[11px] text-slate-400">
                内置 16 位社交顶流名人高清正脸（不出网秒选即玩），联网模式更支持输入任意中外名人姓名实时搜图
              </p>
            </div>
          </div>

          <button
            type="button"
            disabled={busy}
            onClick={onClose}
            className="rounded-lg p-1.5 text-slate-400 hover:bg-slate-800 hover:text-slate-200 disabled:opacity-40"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        {/* Source Mode Tabs */}
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-800/70 bg-slate-900/40 px-6 py-3">
          <div className="inline-flex rounded-xl border border-slate-800 bg-slate-950/80 p-1">
            <button
              type="button"
              onClick={() => setTab('offline')}
              className={`inline-flex items-center gap-1.5 rounded-lg px-3.5 py-1.5 text-xs font-medium transition cursor-pointer ${
                tab === 'offline'
                  ? 'bg-amber-500/20 text-amber-200 border border-amber-500/35'
                  : 'text-slate-400 hover:text-slate-200 border border-transparent'
              }`}
            >
              <Flame className="h-3.5 w-3.5 text-amber-400" />
              内置热梗名人 & 模板（离线秒选）
            </button>

            <button
              type="button"
              onClick={() => setTab('online')}
              className={`inline-flex items-center gap-1.5 rounded-lg px-3.5 py-1.5 text-xs font-medium transition cursor-pointer ${
                tab === 'online'
                  ? 'bg-indigo-500/25 text-indigo-200 border border-indigo-500/40'
                  : 'text-slate-400 hover:text-slate-200 border border-transparent'
              }`}
            >
              <Globe className="h-3.5 w-3.5" />
              在线搜全球任意名人 / 场景
            </button>
          </div>

          {tab === 'offline' && (
            <div className="flex items-center gap-1.5">
              {(
                [
                  {
                    id: 'recommended',
                    label: isTargetSlot
                      ? `推荐造型底图 (${tplCount})`
                      : `🔥 热梗名人 (${celebCount})`,
                  },
                  { id: 'all', label: `全部 (${presets.length})` },
                  { id: 'source', label: `名人正脸 (${celebCount})` },
                  { id: 'target', label: `穿搭底图 (${tplCount})` },
                ] as const
              ).map((f) => (
                <button
                  key={f.id}
                  type="button"
                  onClick={() => setRoleFilter(f.id)}
                  className={`rounded-lg px-2.5 py-1 text-xs transition cursor-pointer ${
                    roleFilter === f.id
                      ? 'bg-slate-800 text-white font-medium'
                      : 'text-slate-400 hover:text-slate-200 hover:bg-slate-800/50'
                  }`}
                >
                  {f.label}
                </button>
              ))}
            </div>
          )}
        </div>

        {/* Error Banner */}
        {(errMsg || onlineError) && (
          <div className="mx-6 mt-4 rounded-xl border border-rose-500/40 bg-rose-500/10 p-3 flex items-center gap-2 text-xs text-rose-200">
            <AlertCircle className="h-4 w-4 text-rose-400 shrink-0" />
            <span>{errMsg || (onlineError as Error)?.message}</span>
          </div>
        )}

        {/* Content Body */}
        <div className="flex-1 overflow-y-auto p-6">
          {tab === 'offline' ? (
            loadingPresets ? (
              <div className="py-20 flex flex-col items-center justify-center gap-3 text-slate-400">
                <Loader2 className="h-7 w-7 animate-spin text-amber-400" />
                <span className="text-xs">正在加载热梗名人库...</span>
              </div>
            ) : (
              <div className="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-4 gap-4">
                {filteredPresets.map((item) => {
                  const isImporting = importingId === item.id;
                  const isCeleb = item.role === 'source';
                  return (
                    <button
                      key={item.id}
                      type="button"
                      disabled={busy}
                      onClick={() => importPresetMut.mutate(item)}
                      className="group relative rounded-xl border border-slate-800 bg-slate-900/70 overflow-hidden text-left hover:border-amber-500/60 transition cursor-pointer disabled:opacity-60"
                    >
                      <div className="relative aspect-[4/5] bg-slate-950 overflow-hidden">
                        <img
                          src={item.preview_url}
                          alt={item.title}
                          loading="lazy"
                          className="h-full w-full object-cover group-hover:scale-105 transition duration-300"
                        />
                        <div
                          className={`absolute top-2 left-2 rounded-md bg-black/75 backdrop-blur-xs px-1.5 py-0.5 text-[10px] font-medium flex items-center gap-1 border ${
                            isCeleb
                              ? 'border-amber-500/40 text-amber-300'
                              : 'border-emerald-500/35 text-emerald-300'
                          }`}
                        >
                          {isCeleb ? (
                            <>
                              <Flame className="h-2.5 w-2.5 text-amber-400" />
                              热梗名人真脸
                            </>
                          ) : (
                            <>
                              <Sparkles className="h-2.5 w-2.5" />
                              场景造型底图
                            </>
                          )}
                        </div>

                        {isImporting && (
                          <div className="absolute inset-0 bg-slate-950/75 backdrop-blur-xs flex flex-col items-center justify-center gap-2 text-xs text-white font-medium">
                            <Loader2 className="h-6 w-6 animate-spin text-amber-400" />
                            <span>锁定人脸中...</span>
                          </div>
                        )}
                      </div>

                      <div className="p-2.5 space-y-1">
                        <div className="text-xs font-semibold text-slate-100 truncate">
                          {item.title}
                        </div>
                        <div className="text-[11px] text-slate-400 truncate">{item.subtitle}</div>
                        <div className="flex flex-wrap gap-1 pt-0.5">
                          {item.tags.slice(0, 3).map((tag) => (
                            <span
                              key={tag}
                              className="rounded bg-slate-800/90 px-1.5 py-0.5 text-[10px] text-slate-300"
                            >
                              {tag}
                            </span>
                          ))}
                        </div>
                      </div>
                    </button>
                  );
                })}
              </div>
            )
          ) : networkMode === 'lan_only' ? (
            <div className="max-w-lg mx-auto my-10 rounded-2xl border border-amber-500/30 bg-amber-500/5 p-6 text-center space-y-4">
              <div className="mx-auto h-11 w-11 rounded-2xl bg-amber-500/15 border border-amber-500/30 flex items-center justify-center text-amber-300">
                <ShieldCheck className="h-5 w-5" />
              </div>
              <div className="space-y-1.5">
                <h3 className="text-sm font-semibold text-slate-100">
                  当前处于「局域网不出网模式 (lan_only)」
                </h3>
                <p className="text-xs text-slate-400 leading-relaxed">
                  内置库已自带<strong className="text-amber-300 font-medium">甲亢哥、马斯克、特朗普、老黄、雷军等 16 位名人</strong>离线直选；如果想在线实时搜索其他明星/网红（如周星驰、梅西、巨石强森等），可点击下方一键开启联网模式。
                </p>
              </div>
              <div className="flex flex-wrap items-center justify-center gap-3 pt-1">
                <button
                  type="button"
                  onClick={() => setTab('offline')}
                  className="rounded-xl border border-slate-700 bg-slate-800 px-4 py-2 text-xs font-medium text-slate-200 hover:bg-slate-700 transition cursor-pointer"
                >
                  直接选内置 16 位热梗名人
                </button>
                <button
                  type="button"
                  disabled={switchOnlineMut.isPending}
                  onClick={() => switchOnlineMut.mutate()}
                  className="inline-flex items-center gap-1.5 rounded-xl bg-indigo-600 px-4 py-2 text-xs font-medium text-white hover:bg-indigo-500 disabled:opacity-50 transition cursor-pointer"
                >
                  {switchOnlineMut.isPending ? (
                    <Loader2 className="h-3.5 w-3.5 animate-spin" />
                  ) : (
                    <Globe className="h-3.5 w-3.5" />
                  )}
                  切换至联网模式搜全球名人
                </button>
              </div>
            </div>
          ) : (
            <div className="space-y-4">
              {/* Online Search Sub-Mode + Input */}
              <div className="space-y-2.5">
                <div className="flex flex-wrap items-center gap-2">
                  <div className="inline-flex rounded-xl border border-slate-800 bg-slate-950 p-0.5">
                    <button
                      type="button"
                      onClick={() => {
                        setOnlineCategory('celeb');
                        setSearchInput('周星驰');
                        setSubmittedQuery('周星驰');
                        setPage(1);
                      }}
                      className={`inline-flex items-center gap-1 rounded-lg px-3 py-1.5 text-xs font-medium transition cursor-pointer ${
                        onlineCategory === 'celeb'
                          ? 'bg-amber-500/20 text-amber-200 border border-amber-500/35'
                          : 'text-slate-400 hover:text-slate-200 border border-transparent'
                      }`}
                    >
                      <Star className="h-3.5 w-3.5 text-amber-400" />
                      搜全球名人 / 网红
                    </button>
                    <button
                      type="button"
                      onClick={() => {
                        setOnlineCategory('scene');
                        setSearchInput('街头时尚');
                        setSubmittedQuery('街头时尚');
                        setPage(1);
                      }}
                      className={`inline-flex items-center gap-1 rounded-lg px-3 py-1.5 text-xs font-medium transition cursor-pointer ${
                        onlineCategory === 'scene'
                          ? 'bg-indigo-500/25 text-indigo-200 border border-indigo-500/40'
                          : 'text-slate-400 hover:text-slate-200 border border-transparent'
                      }`}
                    >
                      <Camera className="h-3.5 w-3.5" />
                      搜穿搭场景底图
                    </button>
                  </div>

                  <form
                    onSubmit={(e) => {
                      e.preventDefault();
                      setPage(1);
                      setSubmittedQuery(
                        searchInput.trim() || (onlineCategory === 'celeb' ? '周星驰' : '街头时尚'),
                      );
                    }}
                    className="flex-1 min-w-[260px] flex gap-2"
                  >
                    <div className="relative flex-1">
                      <Search className="h-4 w-4 text-slate-500 absolute left-3.5 top-1/2 -translate-y-1/2" />
                      <input
                        type="text"
                        value={searchInput}
                        onChange={(e) => setSearchInput(e.target.value)}
                        placeholder={
                          onlineCategory === 'celeb'
                            ? '直接搜中文名、英文名或外号（如：周星驰、憨豆先生、梅西、刘亦菲、Einstein...）'
                            : '输入场景或穿搭风格（如：商务西装、街头时尚、咖啡馆...）'
                        }
                        className="w-full rounded-xl border border-slate-800 bg-slate-900/90 pl-9 pr-3.5 py-2 text-xs text-slate-100 focus:border-indigo-500 focus:outline-none"
                      />
                    </div>
                    <button
                      type="submit"
                      disabled={loadingOnline}
                      className="rounded-xl bg-indigo-600 px-4 py-2 text-xs font-medium text-white hover:bg-indigo-500 disabled:opacity-50 cursor-pointer"
                    >
                      搜索
                    </button>
                  </form>
                </div>

                <div className="flex items-center gap-1.5 flex-wrap">
                  <span className="text-[11px] text-slate-500 mr-1">
                    {onlineCategory === 'celeb' ? '热门人物直达：' : '快捷场景：'}
                  </span>
                  {(onlineCategory === 'celeb' ? CELEB_QUICK_TAGS : SCENE_QUICK_TAGS).map(
                    (label) => (
                      <button
                        key={label}
                        type="button"
                        onClick={() => {
                          setSearchInput(label);
                          setSubmittedQuery(label);
                          setPage(1);
                        }}
                        className={`rounded-lg px-2.5 py-1 text-[11px] transition cursor-pointer ${
                          submittedQuery === label
                            ? 'bg-indigo-500/25 text-indigo-200 border border-indigo-500/40'
                            : 'bg-slate-900 text-slate-400 border border-slate-800 hover:text-slate-200'
                        }`}
                      >
                        {label}
                      </button>
                    ),
                  )}
                </div>
              </div>

              {loadingOnline ? (
                <div className="py-16 flex flex-col items-center justify-center gap-3 text-slate-400">
                  <Loader2 className="h-7 w-7 animate-spin text-indigo-400" />
                  <span className="text-xs">正在检索高清人物肖像...</span>
                </div>
              ) : (onlineRes?.items.length ?? 0) === 0 ? (
                <div className="py-16 text-center text-xs text-slate-500">
                  未检索到相关照片，试试输入人物英文名或换个热门名字
                </div>
              ) : (
                <>
                  <div className="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-4 gap-4">
                    {onlineRes?.items.map((item) => {
                      const isImporting = importingId === item.id;
                      return (
                        <button
                          key={item.id}
                          type="button"
                          disabled={busy}
                          onClick={() => importOnlineMut.mutate(item)}
                          className="group relative rounded-xl border border-slate-800 bg-slate-900/70 overflow-hidden text-left hover:border-indigo-500/60 transition cursor-pointer disabled:opacity-60"
                        >
                          <div className="relative aspect-[4/5] bg-slate-950 overflow-hidden">
                            <img
                              src={item.thumb_url}
                              alt={item.title}
                              loading="lazy"
                              className="h-full w-full object-cover group-hover:scale-105 transition duration-300"
                            />
                            <div className="absolute top-2 left-2 rounded-md bg-black/70 backdrop-blur-xs border border-indigo-400/30 px-1.5 py-0.5 text-[10px] font-medium text-indigo-200 flex items-center gap-1">
                              <CheckCircle2 className="h-2.5 w-2.5 text-emerald-400" />
                              {item.license_label}
                            </div>

                            {isImporting && (
                              <div className="absolute inset-0 bg-slate-950/75 backdrop-blur-xs flex flex-col items-center justify-center gap-2 text-xs text-white font-medium">
                                <Loader2 className="h-6 w-6 animate-spin text-indigo-400" />
                                <span>拉取高清图并框脸...</span>
                              </div>
                            )}
                          </div>

                          <div className="p-2.5 space-y-0.5">
                            <div className="text-xs font-medium text-slate-100 truncate">
                              {item.title}
                            </div>
                            <div className="text-[10px] text-slate-400 truncate">
                              {item.source} · {item.creator}
                            </div>
                          </div>
                        </button>
                      );
                    })}
                  </div>

                  {/* Pagination */}
                  <div className="flex items-center justify-between pt-2 text-xs text-slate-400">
                    <span>
                      检索对象：<code className="text-slate-300">{onlineRes?.translated_query}</code>{' '}
                      · 第 {page} 页
                    </span>
                    <div className="flex items-center gap-2">
                      <button
                        type="button"
                        disabled={page <= 1 || loadingOnline}
                        onClick={() => setPage((p) => Math.max(1, p - 1))}
                        className="inline-flex items-center gap-1 rounded-lg border border-slate-800 bg-slate-900 px-2.5 py-1 hover:bg-slate-800 disabled:opacity-40 cursor-pointer"
                      >
                        <ChevronLeft className="h-3.5 w-3.5" />
                        上一页
                      </button>
                      <button
                        type="button"
                        disabled={(onlineRes?.items.length ?? 0) < 12 || loadingOnline}
                        onClick={() => setPage((p) => p + 1)}
                        className="inline-flex items-center gap-1 rounded-lg border border-slate-800 bg-slate-900 px-2.5 py-1 hover:bg-slate-800 disabled:opacity-40 cursor-pointer"
                      >
                        下一页
                        <ChevronRight className="h-3.5 w-3.5" />
                      </button>
                    </div>
                  </div>
                </>
              )}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
