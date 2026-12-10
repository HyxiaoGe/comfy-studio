import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  AlertCircle,
  CheckCircle2,
  ChevronLeft,
  ChevronRight,
  Globe,
  Library,
  Loader2,
  Search,
  ShieldCheck,
  Sparkles,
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

const ONLINE_QUICK_TAGS = [
  { label: '亚洲女生', query: '亚洲女生' },
  { label: '亚洲男生', query: '亚洲男生' },
  { label: '商务西装', query: '商务西装' },
  { label: '街头时尚', query: '街头时尚' },
  { label: '微笑人像', query: '微笑人像' },
  { label: '欧美女模', query: '欧美女生' },
  { label: '欧美男模', query: '欧美男士' },
  { label: '咖啡日常', query: '咖啡馆日常' },
];

export default function StockGalleryModal({ slot, onClose, onImported }: Props) {
  const qc = useQueryClient();
  const isTargetSlot = slot === 'target';
  const initialQuery = isTargetSlot ? '街头时尚' : '亚洲女生';

  const [tab, setTab] = useState<'offline' | 'online'>('offline');
  const [roleFilter, setRoleFilter] = useState<'recommended' | 'all' | 'source' | 'target'>(
    'recommended',
  );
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
    staleTime: 5 * 60 * 1000,
  });

  const {
    data: onlineRes,
    isFetching: loadingOnline,
    error: onlineError,
  } = useQuery({
    queryKey: ['gallery-online', submittedQuery, page],
    queryFn: () => studioApi.searchOnlineGallery(submittedQuery, page),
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
        title: item.title,
      });
      return { asset, title: item.title };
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
        className="w-full max-w-4xl rounded-2xl border border-slate-800 bg-[#0c121e] shadow-2xl flex flex-col max-h-[86vh] overflow-hidden"
        onClick={(e) => e.stopPropagation()}
      >
        {/* Header */}
        <div className="flex items-center justify-between border-b border-slate-800/80 px-6 py-4">
          <div className="flex items-center gap-2.5">
            <div className="h-8 w-8 rounded-xl bg-indigo-500/15 border border-indigo-500/30 flex items-center justify-center text-indigo-400">
              <Library className="h-4 w-4" />
            </div>
            <div>
              <h2 className="text-base font-semibold text-slate-100">
                {isTargetSlot
                  ? '免版权造型与场景底图库 (Target B)'
                  : slot === 'source_append'
                    ? '从免版权图库补充源人脸参考 (Source A)'
                    : '免版权虚拟人像与源脸库 (Source A)'}
              </h2>
              <p className="text-[11px] text-slate-400">
                全部图源均支持免版权使用；点选后自动导入并检测人脸框，同时保留本地上传入口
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
                  ? 'bg-emerald-500/20 text-emerald-300 border border-emerald-500/30'
                  : 'text-slate-400 hover:text-slate-200 border border-transparent'
              }`}
            >
              <ShieldCheck className="h-3.5 w-3.5" />
              内置虚拟人像精选（不出网可用 · 免肖像权）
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
              在线 CC0 免版权图库检索
            </button>
          </div>

          {tab === 'offline' && (
            <div className="flex items-center gap-1.5">
              {(
                [
                  {
                    id: 'recommended',
                    label: isTargetSlot ? '推荐造型底图' : '推荐高清正脸',
                  },
                  { id: 'all', label: `全部 (${presets.length})` },
                  { id: 'source', label: '正脸模特' },
                  { id: 'target', label: '穿搭底图' },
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
                <Loader2 className="h-7 w-7 animate-spin text-indigo-400" />
                <span className="text-xs">正在加载内置免版权虚拟人像库...</span>
              </div>
            ) : (
              <div className="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-4 gap-4">
                {filteredPresets.map((item) => {
                  const isImporting = importingId === item.id;
                  return (
                    <button
                      key={item.id}
                      type="button"
                      disabled={busy}
                      onClick={() => importPresetMut.mutate(item)}
                      className="group relative rounded-xl border border-slate-800 bg-slate-900/70 overflow-hidden text-left hover:border-emerald-500/60 transition cursor-pointer disabled:opacity-60"
                    >
                      <div className="relative aspect-[4/5] bg-slate-950 overflow-hidden">
                        <img
                          src={item.preview_url}
                          alt={item.title}
                          loading="lazy"
                          className="h-full w-full object-cover group-hover:scale-105 transition duration-300"
                        />
                        <div className="absolute top-2 left-2 rounded-md bg-black/70 backdrop-blur-xs border border-emerald-500/30 px-1.5 py-0.5 text-[10px] font-medium text-emerald-300 flex items-center gap-1">
                          <Sparkles className="h-2.5 w-2.5" />
                          AI 虚拟人 · 免肖像权
                        </div>

                        {isImporting && (
                          <div className="absolute inset-0 bg-slate-950/75 backdrop-blur-xs flex flex-col items-center justify-center gap-2 text-xs text-white font-medium">
                            <Loader2 className="h-6 w-6 animate-spin text-emerald-400" />
                            <span>导入并框脸中...</span>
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
            <div className="max-w-lg mx-auto my-10 rounded-2xl border border-emerald-500/30 bg-emerald-500/5 p-6 text-center space-y-4">
              <div className="mx-auto h-11 w-11 rounded-2xl bg-emerald-500/15 border border-emerald-500/30 flex items-center justify-center text-emerald-300">
                <ShieldCheck className="h-5 w-5" />
              </div>
              <div className="space-y-1.5">
                <h3 className="text-sm font-semibold text-slate-100">
                  当前处于「局域网不出网模式 (lan_only)」
                </h3>
                <p className="text-xs text-slate-400 leading-relaxed">
                  安全网关已物理阻断一切外部互联网连接。你可以直接使用左侧
                  <strong className="text-emerald-300 font-medium">「内置虚拟人像精选」</strong>
                  （100% 内网离线可用），或临时切换至「联网增强模式」检索全球 CC0 公有领域摄影图库。
                </p>
              </div>
              <div className="flex flex-wrap items-center justify-center gap-3 pt-1">
                <button
                  type="button"
                  onClick={() => setTab('offline')}
                  className="rounded-xl border border-slate-700 bg-slate-800 px-4 py-2 text-xs font-medium text-slate-200 hover:bg-slate-700 transition cursor-pointer"
                >
                  使用内置离线精选库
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
                  切换至联网模式并开启搜图
                </button>
              </div>
            </div>
          ) : (
            <div className="space-y-4">
              {/* Search Bar + Quick Tags */}
              <div className="space-y-2.5">
                <form
                  onSubmit={(e) => {
                    e.preventDefault();
                    setPage(1);
                    setSubmittedQuery(searchInput.trim() || '人像');
                  }}
                  className="flex gap-2"
                >
                  <div className="relative flex-1">
                    <Search className="h-4 w-4 text-slate-500 absolute left-3.5 top-1/2 -translate-y-1/2" />
                    <input
                      type="text"
                      value={searchInput}
                      onChange={(e) => setSearchInput(e.target.value)}
                      placeholder="输入中文或英文搜无版权人像（如：亚洲女生、商务西装、街头穿搭、glasses...）"
                      className="w-full rounded-xl border border-slate-800 bg-slate-900/90 pl-9 pr-3.5 py-2 text-xs text-slate-100 focus:border-indigo-500 focus:outline-none"
                    />
                  </div>
                  <button
                    type="submit"
                    disabled={loadingOnline}
                    className="rounded-xl bg-indigo-600 px-4 py-2 text-xs font-medium text-white hover:bg-indigo-500 disabled:opacity-50 cursor-pointer"
                  >
                    搜索免版权图
                  </button>
                </form>

                <div className="flex items-center gap-1.5 flex-wrap">
                  <span className="text-[11px] text-slate-500 mr-1">快捷分类：</span>
                  {ONLINE_QUICK_TAGS.map((t) => (
                    <button
                      key={t.label}
                      type="button"
                      onClick={() => {
                        setSearchInput(t.query);
                        setSubmittedQuery(t.query);
                        setPage(1);
                      }}
                      className={`rounded-lg px-2.5 py-1 text-[11px] transition cursor-pointer ${
                        submittedQuery === t.query
                          ? 'bg-indigo-500/25 text-indigo-200 border border-indigo-500/40'
                          : 'bg-slate-900 text-slate-400 border border-slate-800 hover:text-slate-200'
                      }`}
                    >
                      {t.label}
                    </button>
                  ))}
                </div>
              </div>

              {loadingOnline ? (
                <div className="py-16 flex flex-col items-center justify-center gap-3 text-slate-400">
                  <Loader2 className="h-7 w-7 animate-spin text-indigo-400" />
                  <span className="text-xs">正在检索 CC0 公有领域人像摄影...</span>
                </div>
              ) : (onlineRes?.items.length ?? 0) === 0 ? (
                <div className="py-16 text-center text-xs text-slate-500">
                  未检索到相关免版权人像，请尝试换个关键词（如「微笑人像」、「街头时尚」）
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
                      检索词：<code className="text-slate-300">{onlineRes?.translated_query}</code>{' '}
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
