// 新建演员时的短剧角色模板（按题材分组）


export default function TemplatePicker({
  currentTemplate,
  form,
  switchTemplate,
  templateGenres,
  templates,
  usedTemplates,
}) {
  return (
    <>
      {!form.id && templates.length ? (
        <div className="space-y-1.5 rounded-lg border border-slate-800 bg-[#090d14] p-2">
          <div className="flex items-center gap-1.5 flex-wrap">
            <span className="text-[10.5px] text-slate-500 w-9 shrink-0">模板</span>
            <button
              type="button"
              onClick={() => switchTemplate(null)}
              className={`rounded-full px-2.5 py-0.5 text-[11px] border cursor-pointer ${
                !form.templateId
                  ? 'border-blue-400/60 bg-blue-500/20 text-blue-100'
                  : 'border-slate-700 text-slate-400 hover:text-slate-200'
              }`}
            >
              空白
            </button>
          </div>
          {templateGenres.map((g) => (
            <div key={g} className="flex items-center gap-1.5 flex-wrap">
              <span className="text-[10.5px] text-slate-500 w-9 shrink-0">{g}</span>
              {templates
                .filter((t) => t.genre === g)
                .map((t) => {
                  const active = form.templateId === t.id;
                  return (
                    <button
                      key={t.id}
                      type="button"
                      title={`${t.role_type} · ${t.persona}`}
                      onClick={() => switchTemplate(t)}
                      className={`rounded-full px-2.5 py-0.5 text-[11px] border cursor-pointer ${
                        active
                          ? 'border-amber-400/70 bg-amber-500/20 text-amber-100'
                          : 'border-slate-700 text-slate-300 hover:border-amber-400/40'
                      }`}
                    >
                      {t.label}
                      {usedTemplates.has(t.id) ? <span className="ml-1 text-emerald-400">✓</span> : null}
                    </button>
                  );
                })}
            </div>
          ))}
          {currentTemplate ? (
            <p className="text-[10.5px] text-slate-500 leading-relaxed">
              {currentTemplate.role_type} · {currentTemplate.persona}
            </p>
          ) : null}
        </div>
      ) : null}
    </>
  );
}
