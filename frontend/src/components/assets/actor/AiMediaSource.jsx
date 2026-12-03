// 素材来源「AI 生成」：外貌描述 → 定妆照候选、同脸换造型、AI 音色设计
import { Check, Loader2, Mic, Play, Square, Wand2 } from 'lucide-react';
import AutoGrowTextarea from '../../ui/AutoGrowTextarea';

export default function AiMediaSource({
  artStyles,
  busy,
  candidates,
  defaultArtStyle,
  editPrompt,
  form,
  handleDesignVoice,
  handleGeneratePortraits,
  inputCls,
  patch,
  playingVoice,
  recent,
  recentVoices,
  setEditPrompt,
  setShowAllRecent,
  showAllRecent,
  toggleVoice,
}) {
  return (
    <div className="space-y-3">
      <div className="space-y-1.5">
        <span className="text-[11px] font-medium text-cyan-200">外貌描述（AI 生成定妆照）</span>
        <AutoGrowTextarea
          minHeight={52}
          value={form.appearance}
          onChange={(e) => patch({ appearance: e.target.value })}
          placeholder="少写细节、多写特征：年龄、发型发色、一两个五官特点、服装、神态（画风和构图会自动补上）"
          className={`${inputCls} leading-relaxed`}
        />
        <div className="flex flex-wrap items-center gap-2">
          {artStyles.length ? (
            <select
              value={form.artStyle || defaultArtStyle}
              onChange={(e) => patch({ artStyle: e.target.value })}
              title="同一部剧的角色请保持同一画风"
              className="rounded-lg border border-slate-700/80 bg-[#090d14] px-2 py-1.5 text-[11px] text-slate-200 focus:outline-none focus:border-blue-500"
            >
              {artStyles.map((o) => (
                <option key={o.value} value={o.value}>
                  画风：{o.label}
                </option>
              ))}
            </select>
          ) : null}
          <button
            type="button"
            disabled={Boolean(busy)}
            onClick={() => handleGeneratePortraits('create')}
            className="inline-flex items-center gap-1 rounded-lg border border-cyan-500/40 bg-cyan-500/15 hover:bg-cyan-500/25 disabled:opacity-45 px-2.5 py-1.5 text-[11px] font-medium text-cyan-100 cursor-pointer"
          >
            {busy === 'portrait' ? <Loader2 className="w-3 h-3 animate-spin" /> : <Wand2 className="w-3 h-3" />}
            <span>{busy === 'portrait' ? '生成中（约 20~40 秒）…' : '生成 4 张候选'}</span>
          </button>
          {form.imageFilename ? (
            <>
              <input
                type="text"
                value={editPrompt}
                onChange={(e) => setEditPrompt(e.target.value)}
                placeholder="换造型：如「换成古装红色嫁衣，头戴凤冠」"
                className="flex-1 min-w-[180px] rounded-lg border border-slate-700/80 bg-[#090d14] px-2.5 py-1.5 text-[11px] text-slate-100 placeholder:text-slate-500 focus:outline-none focus:border-blue-500"
              />
              <button
                type="button"
                disabled={Boolean(busy)}
                onClick={() => handleGeneratePortraits('edit')}
                title="保持当前定妆照的脸不变，只改服装、发型或场景"
                className="inline-flex items-center gap-1 rounded-lg border border-violet-500/40 bg-violet-500/15 hover:bg-violet-500/25 disabled:opacity-45 px-2.5 py-1.5 text-[11px] font-medium text-violet-100 cursor-pointer"
              >
                {busy === 'edit' ? <Loader2 className="w-3 h-3 animate-spin" /> : <Wand2 className="w-3 h-3" />}
                <span>同一张脸换造型</span>
              </button>
            </>
          ) : null}
        </div>
        {candidates.length ? (
          <div className="grid grid-cols-4 gap-2">
            {candidates.map((c) => {
              const picked = form.imageFilename === c.filename;
              return (
                <button
                  key={c.filename}
                  type="button"
                  onClick={() => patch({ imageFilename: c.filename, imageUrl: c.url, imageBase64: '', imageSource: c.source || '' })}
                  title={c.source ? `由 ${c.source} 生成` : ''}
                  className={`relative aspect-[3/4] rounded-lg overflow-hidden border-2 cursor-pointer ${
                    picked ? 'border-emerald-400' : 'border-transparent hover:border-slate-500'
                  }`}
                >
                  <img src={c.url} alt="候选" className="w-full h-full object-cover" />
                  {picked ? (
                    <span className="absolute top-1 right-1 rounded-full bg-emerald-500 p-0.5">
                      <Check className="w-3 h-3 text-white" />
                    </span>
                  ) : null}
                </button>
              );
            })}
          </div>
        ) : null}
        {!recent.filter((r) => !candidates.some((c) => c.filename === r.filename)).length ? (
          <button
            type="button"
            onClick={() => setShowAllRecent((v) => !v)}
            className="text-[10.5px] text-slate-500 hover:text-slate-300 cursor-pointer"
          >
            {showAllRecent ? '只看本角色的候选' : '这个角色还没有生成过候选 · 看全部角色的候选'}
          </button>
        ) : null}
        {recent.filter((r) => !candidates.some((c) => c.filename === r.filename)).length ? (
          <div className="space-y-1">
            <div className="flex items-center justify-between gap-2">
              <span className="text-[10.5px] text-slate-500">
                {showAllRecent ? '最近 7 天生成过的全部候选' : '这个角色最近 7 天生成过的候选'}（点一张直接用，不再花钱）
              </span>
              <button
                type="button"
                onClick={() => setShowAllRecent((v) => !v)}
                className="text-[10.5px] text-slate-400 hover:text-slate-200 cursor-pointer shrink-0"
              >
                {showAllRecent ? '只看本角色' : '看全部'}
              </button>
            </div>
            <div className="flex gap-1.5 overflow-x-auto pb-1">
              {recent
                .filter((r) => !candidates.some((c) => c.filename === r.filename))
                .map((c) => {
                  const picked = form.imageFilename === c.filename;
                  return (
                    <button
                      key={c.filename}
                      type="button"
                      title={`由 ${c.source || '未知模型'} 生成${c.used ? '（已被某个演员用作定妆照）' : ''}`}
                      onClick={() => patch({ imageFilename: c.filename, imageUrl: c.url, imageBase64: '', imageSource: c.source || '' })}
                      className={`relative shrink-0 w-16 aspect-[3/4] rounded-md overflow-hidden border-2 cursor-pointer ${
                        picked ? 'border-emerald-400' : 'border-transparent hover:border-slate-500'
                      }`}
                    >
                      <img src={c.url} alt="候选" loading="lazy" className="w-full h-full object-cover" />
                      {c.used ? (
                        <span className="absolute bottom-0 inset-x-0 bg-black/60 text-[9px] text-slate-300 text-center">已用</span>
                      ) : null}
                    </button>
                  );
                })}
            </div>
          </div>
        ) : null}
      </div>
      <div className="space-y-1.5">
        <span className="text-[11px] font-medium text-emerald-200">声音描述（AI 设计原创音色）</span>
        <AutoGrowTextarea
          minHeight={36}
          value={form.voicePrompt}
          onChange={(e) => patch({ voicePrompt: e.target.value })}
          placeholder="性别、年龄、音调、语速、情绪，如：28岁男性，低沉有磁性，语速偏慢，语气冷峻"
          className={`${inputCls} leading-relaxed`}
        />
        <AutoGrowTextarea
          minHeight={36}
          value={form.sampleLine}
          onChange={(e) => patch({ sampleLine: e.target.value })}
          placeholder="试音台词（15~200 字，建议 40~60 字约 10 秒，会作为 H3 克隆原声的参考样本）"
          className={`${inputCls} leading-relaxed`}
        />
        <button
          type="button"
          disabled={Boolean(busy)}
          onClick={handleDesignVoice}
          className="inline-flex items-center gap-1 rounded-lg border border-emerald-500/40 bg-emerald-500/15 hover:bg-emerald-500/25 disabled:opacity-45 px-2.5 py-1.5 text-[11px] font-medium text-emerald-100 cursor-pointer"
        >
          {busy === 'voice' ? <Loader2 className="w-3 h-3 animate-spin" /> : <Mic className="w-3 h-3" />}
          <span>{busy === 'voice' ? '设计音色中（约 20 秒）…' : form.audioFilename ? '重新设计音色' : '设计音色并试听'}</span>
        </button>
        {recentVoices.length ? (
          <div className="space-y-1">
            <span className="text-[10.5px] text-slate-500">
              {showAllRecent ? '最近 7 天设计过的全部音色' : '这个角色最近 7 天设计过的音色'}（试听后点「用这个」，不再花钱）
            </span>
            {recentVoices.map((v) => {
              const picked = form.audioFilename === v.filename;
              return (
                <div
                  key={v.filename}
                  className={`flex items-center gap-2 rounded-lg border px-2 py-1.5 ${
                    picked ? 'border-emerald-400/60 bg-emerald-500/10' : 'border-slate-800 bg-[#090d14]'
                  }`}
                >
                  <button
                    type="button"
                    onClick={() => toggleVoice(v.filename, v.url)}
                    className="rounded-full border border-emerald-500/40 bg-emerald-500/10 p-1 text-emerald-200 cursor-pointer"
                  >
                    {playingVoice === v.filename ? (
                      <Square className="w-2.5 h-2.5 fill-current" />
                    ) : (
                      <Play className="w-2.5 h-2.5 fill-current" />
                    )}
                  </button>
                  <span className="text-[10.5px] text-slate-400 tabular-nums shrink-0">
                    {new Date(v.createdAt * 1000).toLocaleString([], { month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit' })}
                    {' · '}
                    {v.duration}s
                  </span>
                  <span className="flex-1 min-w-0 truncate text-[10.5px] text-slate-500" title={v.voicePrompt || v.previewText}>
                    {v.voicePrompt || v.previewText || '（旧版本未记录描述）'}
                  </span>
                  {v.used ? <span className="text-[10px] text-slate-500 shrink-0">已用</span> : null}
                  <button
                    type="button"
                    disabled={picked}
                    onClick={() =>
                      patch({
                        audioFilename: v.filename,
                        audioUrl: v.url,
                        audioDuration: v.duration,
                        voiceId: v.voiceId || '',
                      })
                    }
                    className="rounded-md border border-slate-700 px-2 py-0.5 text-[10.5px] text-slate-200 hover:bg-slate-800 disabled:opacity-50 cursor-pointer shrink-0"
                  >
                    {picked ? '已选' : '用这个'}
                  </button>
                </div>
              );
            })}
          </div>
        ) : null}
      </div>
    </div>
  );
}
