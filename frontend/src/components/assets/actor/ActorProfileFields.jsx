// 定妆照预览、名字 / 题材 / 定位 / 性别 / 年龄、人设、原声与标志音效
import { Check, Play, Square } from 'lucide-react';
import AutoGrowTextarea from '../../ui/AutoGrowTextarea';
import { AGE_GROUPS, GENDERS } from '../actorFormData';

export default function ActorProfileFields({
  form,
  genres,
  inputCls,
  patch,
  playingVoice,
  roleTypes,
  sfxList,
  toggleVoice,
}) {
  return (
    <div className="grid grid-cols-[96px_minmax(0,1fr)] gap-3">
      <div className="relative aspect-square rounded-lg border border-slate-800 bg-black overflow-hidden flex items-center justify-center">
        {form.imageUrl ? (
          <img
            src={form.imageUrl}
            alt="定妆照"
            title={form.imageSource ? `定妆照来源：${form.imageSource}` : ''}
            className="w-full h-full object-cover"
          />
        ) : (
          <span className="text-[10px] text-slate-600">待选定妆照</span>
        )}
      </div>
      <div className="space-y-2 min-w-0">
        <input
          type="text"
          value={form.name}
          onChange={(e) => patch({ name: e.target.value })}
          placeholder="角色名字（如：顾景深）"
          className={inputCls}
        />
        <div className="grid grid-cols-4 gap-1.5">
          {[
            ['genre', '题材', genres],
            ['roleType', '定位', roleTypes],
            ['gender', '性别', GENDERS],
            ['ageGroup', '年龄', AGE_GROUPS],
          ].map(([key, label, opts]) => (
            <select
              key={key}
              value={form[key] || ''}
              onChange={(e) => patch({ [key]: e.target.value })}
              className="rounded-lg border border-slate-700/80 bg-[#090d14] px-1.5 py-1.5 text-[11px] text-slate-200 focus:outline-none focus:border-blue-500"
            >
              <option value="">{label}</option>
              {opts.map((o) => (
                <option key={o} value={o}>
                  {o}
                </option>
              ))}
            </select>
          ))}
        </div>
        <AutoGrowTextarea
          minHeight={40}
          value={form.persona}
          onChange={(e) => patch({ persona: e.target.value })}
          placeholder="人设与口癖备注（如：暴躁神经质、口头禅 Tight! Tight! Tight!）"
          className={`${inputCls} leading-relaxed`}
        />
        {form.audioUrl ? (
          <div className="flex items-center gap-2 rounded-lg border border-emerald-500/30 bg-emerald-500/10 px-2 py-1.5">
            <Check className="w-3.5 h-3.5 text-emerald-300" />
            <span className="text-[11px] text-emerald-200">已绑定原声</span>
            <span className="text-[11px] text-emerald-300 tabular-nums">{form.audioDuration}s</span>
            <button
              type="button"
              onClick={() => toggleVoice(form.audioFilename, form.audioUrl)}
              className="inline-flex items-center gap-1 rounded-full border border-emerald-500/40 px-2 py-0.5 text-[11px] text-emerald-100 hover:bg-emerald-500/20 cursor-pointer"
            >
              {playingVoice === form.audioFilename ? (
                <Square className="w-2.5 h-2.5 fill-current" />
              ) : (
                <Play className="w-2.5 h-2.5 fill-current" />
              )}
              <span>{playingVoice === form.audioFilename ? '停止' : '试听'}</span>
              <span className="text-[10px] text-emerald-300/60">空格</span>
            </button>
            <button
              type="button"
              onClick={() => patch({ audioFilename: '', audioUrl: '', audioDuration: 0, voiceId: '' })}
              className="ml-auto text-[11px] text-slate-500 hover:text-rose-300 cursor-pointer"
            >
              移除
            </button>
          </div>
        ) : (
          <p className="text-[11px] text-slate-500">未绑定原声（不开口的角色可以留空）</p>
        )}
        {sfxList.length ? (
          <div className="flex items-center gap-2">
            <span className="text-[11px] text-slate-400 shrink-0">标志音效</span>
            <select
              value={form.signatureSfxId || ''}
              onChange={(e) => patch({ signatureSfxId: e.target.value })}
              className="min-w-0 flex-1 rounded-lg border border-slate-700/80 bg-[#090d14] px-2 py-1 text-[11px] text-slate-200 focus:outline-none focus:border-blue-500"
            >
              <option value="">无（不关联音效）</option>
              {sfxList.map((x) => (
                <option key={x.id} value={x.id}>
                  {x.name}
                </option>
              ))}
            </select>
            {form.signatureSfxId && sfxList.find((x) => x.id === form.signatureSfxId)?.url ? (
              <button
                type="button"
                onClick={() => {
                  const x = sfxList.find((y) => y.id === form.signatureSfxId);
                  toggleVoice(`sfx:${x.id}`, x.url);
                }}
                className="inline-flex items-center gap-1 rounded-full border border-amber-500/40 px-2 py-0.5 text-[11px] text-amber-100 hover:bg-amber-500/15 cursor-pointer shrink-0"
              >
                {playingVoice === `sfx:${form.signatureSfxId}` ? (
                  <Square className="w-2.5 h-2.5 fill-current" />
                ) : (
                  <Play className="w-2.5 h-2.5 fill-current" />
                )}
                <span>{playingVoice === `sfx:${form.signatureSfxId}` ? '停止' : '试听'}</span>
                {!form.audioUrl ? <span className="text-[10px] text-amber-300/60">空格</span> : null}
              </button>
            ) : null}
          </div>
        ) : null}
      </div>
    </div>
  );
}
