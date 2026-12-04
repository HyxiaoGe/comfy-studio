// 剧组资产库弹窗：演员库 / 音效库两个页签，演员编辑表单见 assets/ActorForm.jsx
import { Drama, Music, Play, Plus, Square, Trash2, UserMinus, UserPlus, Users, X } from 'lucide-react';
import { useEffect, useRef, useState } from 'react';
import { ActorForm } from './assets/ActorForm';
import { EMPTY_FORM, actorToForm, clearDraft, loadDraft } from './assets/actorFormData';
import { SfxTab } from './assets/SfxTab';
import { useAudioPreview } from './assets/useAudioPreview';
import { useToast } from './ui/ToastProvider';

export default function AssetLibraryModal({
  open,
  onClose,
  actors = [],
  sfxList = [],
  refImages = [],
  canEditProject = false,
  onToggleActor,
  onRefresh,
}) {
  const { pushToast } = useToast();
  const [tab, setTab] = useState('actors');
  const [formInit, setFormInit] = useState(null);
  const [meta, setMeta] = useState({ templates: [], genres: [], roleTypes: [], aiAvailable: false });
  const [genreFilter, setGenreFilter] = useState('全部');
  const [draft, setDraft] = useState(null);
  const backdropDownRef = useRef(false);

  useEffect(() => {
    if (open && !formInit) setDraft(loadDraft());
  }, [open, formInit]);
  const { playingKey, toggle } = useAudioPreview();

  useEffect(() => {
    if (!open) return;
    fetch('/api/actor-templates')
      .then((r) => (r.ok ? r.json() : null))
      .then((d) => d && setMeta(d))
      .catch(() => {});
  }, [open]);

  useEffect(() => {
    if (!open) return undefined;
    onRefresh?.();
    const onKey = (e) => {
      if (e.key === 'Escape') onClose?.();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);

  if (!open) return null;

  const mountedIds = new Set(refImages.map((r) => r.actorId).filter(Boolean));
  const genreTabs = ['全部', ...(meta.genres || []), '未分类'];
  const visibleActors = actors.filter((a) =>
    genreFilter === '全部' ? true : genreFilter === '未分类' ? !a.genre : a.genre === genreFilter
  );
  const usedTemplates = new Set(actors.map((a) => a.templateId).filter(Boolean));

  const handleDeleteActor = async (a) => {
    if (!window.confirm(`确定从演员库删除「${a.name}」？（已挂载到项目里的角色不受影响）`)) return;
    const r = await fetch(`/api/actors/${encodeURIComponent(a.id)}`, { method: 'DELETE' });
    if (r.ok) {
      pushToast('已删除演员', 'info');
      onRefresh?.();
    }
  };

  return (
    <div
      className="fixed inset-0 z-[70] bg-black/70 backdrop-blur-sm flex items-start justify-center p-4 overflow-y-auto"
      onMouseDown={(e) => {
        // 只有按下和松开都落在遮罩本身时才关闭，避免在输入框里拖选文字拖到外面时误关
        backdropDownRef.current = e.target === e.currentTarget;
      }}
      onMouseUp={(e) => {
        if (backdropDownRef.current && e.target === e.currentTarget) onClose?.();
        backdropDownRef.current = false;
      }}
    >
      <div className="w-full max-w-4xl mt-8 rounded-2xl border border-slate-800 bg-[#0d1320] shadow-2xl shadow-black/60">
        <div className="flex items-center justify-between gap-3 px-5 py-3.5 border-b border-slate-800">
          <div className="flex items-center gap-2">
            <Drama className="w-4 h-4 text-amber-300" />
            <h2 className="text-sm font-bold text-slate-100">🎭 剧组资产库</h2>
            <span className="text-[11px] text-slate-500">跨项目复用的演员与音效</span>
          </div>
          <div className="flex items-center gap-2">
            <div className="flex items-center gap-1 rounded-lg border border-slate-800 bg-[#090d14] p-0.5">
              {[
                { v: 'actors', label: `演员库 (${actors.length})`, Icon: Users },
                { v: 'sfx', label: `音效库 (${sfxList.length})`, Icon: Music },
              ].map(({ v, label, Icon }) => (
                <button
                  key={v}
                  type="button"
                  onClick={() => setTab(v)}
                  className={`inline-flex items-center gap-1 rounded-md px-2.5 py-1 text-xs cursor-pointer ${
                    tab === v ? 'bg-slate-700 text-white' : 'text-slate-400 hover:text-slate-200'
                  }`}
                >
                  <Icon className="w-3.5 h-3.5" />
                  <span>{label}</span>
                </button>
              ))}
            </div>
            <button
              type="button"
              onClick={onClose}
              className="rounded-lg p-1.5 text-slate-400 hover:text-white hover:bg-slate-800 cursor-pointer"
            >
              <X className="w-4 h-4" />
            </button>
          </div>
        </div>

        <div className="p-5 space-y-4">
          {tab === 'actors' ? (
            <>
              {formInit ? (
                <ActorForm
                  key={formInit.id || formInit._k || 'new'}
                  initial={formInit}
                  nav={(() => {
                    if (!formInit.id) return null;
                    const list = visibleActors.some((x) => x.id === formInit.id) ? visibleActors : actors;
                    const i = list.findIndex((x) => x.id === formInit.id);
                    if (i < 0) return null;
                    const n = list.length;
                    return {
                      index: i,
                      total: n,
                      onPrev: () => setFormInit(actorToForm(list[(i - 1 + n) % n])),
                      onNext: () => setFormInit(actorToForm(list[(i + 1) % n])),
                    };
                  })()}
                  templates={meta.templates || []}
                  usedTemplates={usedTemplates}
                  sfxList={sfxList}
                  aiAvailable={meta.aiAvailable}
                  genres={meta.genres || []}
                  roleTypes={meta.roleTypes || []}
                  artStyles={meta.artStyles || []}
                  defaultArtStyle={meta.defaultArtStyle || 'bjd3d'}
                  onCancel={() => setFormInit(null)}
                  onSaved={() => {
                    setFormInit(null);
                    onRefresh?.();
                  }}
                />
              ) : (
                <div className="space-y-2">
                  {draft ? (
                    <div className="flex items-center gap-2 rounded-lg border border-emerald-500/40 bg-emerald-500/10 px-3 py-2 text-xs text-emerald-100">
                      <span className="flex-1">
                        有一个未保存的演员草稿：{draft.name || '未命名'}
                        {draft.imageFilename ? '（已选定妆照）' : ''}
                        {draft.audioFilename ? '（已设计音色）' : ''}
                      </span>
                      <button
                        type="button"
                        onClick={() => setFormInit({ ...draft, _k: Date.now() })}
                        className="rounded-md bg-emerald-600 hover:bg-emerald-500 px-2.5 py-1 text-[11px] font-semibold text-white cursor-pointer"
                      >
                        继续编辑
                      </button>
                      <button
                        type="button"
                        onClick={() => {
                          clearDraft();
                          setDraft(null);
                        }}
                        className="rounded-md border border-slate-600 px-2 py-1 text-[11px] text-slate-300 cursor-pointer"
                      >
                        丢弃
                      </button>
                    </div>
                  ) : null}
                  <div className="flex items-center gap-2 flex-wrap">
                    <button
                      type="button"
                      onClick={() => setFormInit({ ...EMPTY_FORM, _k: Date.now() })}
                      className="inline-flex items-center gap-1.5 rounded-lg bg-blue-600 hover:bg-blue-500 px-3 py-1.5 text-xs font-semibold text-white cursor-pointer"
                    >
                      <Plus className="w-3.5 h-3.5" />
                      <span>新建演员</span>
                    </button>
                    <span className="text-[11px] text-slate-500">可以从 {meta.templates.length} 个短剧角色模板开始，也可以空白新建</span>
                    {!meta.aiAvailable ? (
                      <span className="text-[11px] text-amber-300">未配置 DASHSCOPE_API_KEY，AI 生成不可用</span>
                    ) : null}
                  </div>
                </div>
              )}

              {!formInit ? (
              <>
              <div className="flex items-center gap-1 flex-wrap">
                {genreTabs.map((g) => {
                  const count =
                    g === '全部' ? actors.length : g === '未分类' ? actors.filter((a) => !a.genre).length : actors.filter((a) => a.genre === g).length;
                  if (g !== '全部' && count === 0) return null;
                  return (
                    <button
                      key={g}
                      type="button"
                      onClick={() => setGenreFilter(g)}
                      className={`rounded-full px-2.5 py-0.5 text-[11px] cursor-pointer border ${
                        genreFilter === g
                          ? 'border-blue-400/60 bg-blue-500/20 text-blue-100'
                          : 'border-slate-700 bg-[#090d14] text-slate-400 hover:text-slate-200'
                      }`}
                    >
                      {g} {count}
                    </button>
                  );
                })}
              </div>

              <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-4 gap-3">
                {visibleActors.map((a) => {
                  const mounted =
                    mountedIds.has(a.id) ||
                    Boolean(a.imageFilename && refImages.some((r) => r.filename === a.imageFilename));
                  const full = !mounted && refImages.length >= 5;
                  const openEdit = () => setFormInit(actorToForm(a));
                  const stop = (fn) => (e) => {
                    e.stopPropagation();
                    fn();
                  };
                  return (
                    <div
                      key={a.id}
                      role="button"
                      tabIndex={0}
                      title={`点击编辑「${a.name}」`}
                      onClick={openEdit}
                      onKeyDown={(e) => {
                        if (e.key === 'Enter' || e.key === ' ') {
                          e.preventDefault();
                          openEdit();
                        }
                      }}
                      className={`group rounded-xl border overflow-hidden bg-[#0c121e] flex flex-col cursor-pointer transition-colors hover:border-blue-400/60 focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-500/60 ${
                        mounted ? 'border-emerald-500/50' : 'border-slate-800'
                      }`}
                    >
                      <div className="relative aspect-[3/4] overflow-hidden bg-black">
                        {a.imageUrl ? (
                          <img
                            src={a.imageUrl}
                            alt={a.name}
                            title={a.imageSource ? `定妆照来源：${a.imageSource}` : ''}
                            className="absolute inset-0 w-full h-full object-cover object-top transition-transform duration-300 group-hover:scale-[1.02]"
                          />
                        ) : (
                          <div className="absolute inset-0 flex items-center justify-center text-[11px] text-slate-600">
                            无头像
                          </div>
                        )}
                        {a.hasVoice ? (
                          <button
                            type="button"
                            onClick={stop(() => toggle(a.id, a.audioUrl))}
                            className="absolute bottom-1.5 right-1.5 inline-flex items-center gap-1 rounded-full bg-emerald-950/90 border border-emerald-400/50 px-2 py-0.5 text-[10px] text-emerald-200 cursor-pointer"
                          >
                            {playingKey === a.id ? (
                              <Square className="w-2.5 h-2.5 fill-current" />
                            ) : (
                              <Play className="w-2.5 h-2.5 fill-current" />
                            )}
                            <span>{a.audioDuration}s 原声</span>
                          </button>
                        ) : a.signatureSfxUrl ? (
                          <button
                            type="button"
                            title={a.signatureSfxName}
                            onClick={stop(() => toggle(`sfx:${a.id}`, a.signatureSfxUrl))}
                            className="absolute bottom-1.5 right-1.5 inline-flex items-center gap-1 rounded-full bg-amber-950/90 border border-amber-400/50 px-2 py-0.5 text-[10px] text-amber-200 cursor-pointer"
                          >
                            {playingKey === `sfx:${a.id}` ? (
                              <Square className="w-2.5 h-2.5 fill-current" />
                            ) : (
                              <Play className="w-2.5 h-2.5 fill-current" />
                            )}
                            <span>标志音效</span>
                          </button>
                        ) : (
                          <span className="absolute bottom-1.5 right-1.5 rounded-full bg-slate-950/85 border border-slate-700 px-2 py-0.5 text-[10px] text-slate-400">
                            无台词
                          </span>
                        )}
                      </div>
                      <div className="p-2.5 flex-1 flex flex-col gap-1.5">
                        <div className="flex items-center justify-between gap-1">
                          <span className="text-xs font-bold text-slate-100 truncate">
                            {a.name}
                            {a.roleType ? (
                              <span className="ml-1 rounded border border-slate-700 px-1 text-[9.5px] font-normal text-slate-400">
                                {a.roleType}
                              </span>
                            ) : null}
                          </span>
                          <div className="flex items-center gap-0.5">
                            <button
                              type="button"
                              title="删除"
                              onClick={stop(() => handleDeleteActor(a))}
                              className="rounded p-1 text-slate-500 hover:text-rose-300 cursor-pointer"
                            >
                              <Trash2 className="w-3 h-3" />
                            </button>
                          </div>
                        </div>
                        <p className="text-[11px] leading-snug text-slate-400 line-clamp-2 min-h-[2.4em]" title={a.persona}>
                          {a.persona || '暂无人设备注'}
                        </p>
                        {canEditProject ? (
                          <button
                            type="button"
                            disabled={full || !a.imageUrl}
                            onClick={stop(() => onToggleActor?.(a))}
                            title={full ? '当前项目最多挂载 5 位演员' : ''}
                            className={`mt-auto inline-flex items-center justify-center gap-1 rounded-lg px-2 py-1 text-[11px] font-medium cursor-pointer disabled:opacity-40 disabled:cursor-not-allowed ${
                              mounted
                                ? 'border border-emerald-500/50 bg-emerald-500/15 text-emerald-200 hover:bg-rose-500/15 hover:text-rose-200 hover:border-rose-500/40'
                                : 'border border-slate-700 bg-[#111827] text-slate-200 hover:bg-slate-800'
                            }`}
                          >
                            {mounted ? <UserMinus className="w-3 h-3" /> : <UserPlus className="w-3 h-3" />}
                            <span>{mounted ? '已加入（点击移出）' : '加入当前项目'}</span>
                          </button>
                        ) : null}
                      </div>
                    </div>
                  );
                })}
              </div>
              {actors.length === 0 ? (
                <p className="text-center text-xs text-slate-500 py-6">
                  演员库还是空的，点「新建演员」从短剧角色模板开始建档
                </p>
              ) : null}
              </>
              ) : null}
            </>
          ) : (
            <SfxTab sfxList={sfxList} onRefresh={onRefresh} />
          )}
        </div>
      </div>
    </div>
  );
}
