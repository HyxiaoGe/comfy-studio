// 固定角色参考图：从演员库选角、上传参考图、绑定原声
import { Check, Loader2, Mic, Play, Square, Upload, UserCheck, Volume2, X } from 'lucide-react';

export default function CastPanel({
  actors,
  bindingVoiceKey,
  castGenre,
  h3Ref2vReady,
  kontextReady,
  onBindRefVoice,
  onClearRefVoice,
  onOpenAssetLibrary,
  onRemoveRefImage,
  onRenameRefImage,
  onToggleActor,
  onUploadRefImage,
  playingVoiceKey,
  refImages,
  refInputRef,
  setCastGenre,
  setSliceDuration,
  setSliceStart,
  sliceDuration,
  sliceStart,
  togglePlayRefVoice,
  voiceInputRef,
  voiceTargetRef,
}) {
  return (
    <div className="rounded-xl border border-slate-800/90 bg-[#0c121e]/80 p-3 space-y-2.5">
      <div className="flex items-center justify-between gap-2 flex-wrap">
        <span className="inline-flex items-center gap-1.5 text-xs font-semibold text-slate-200">
          <UserCheck className="w-3.5 h-3.5 text-emerald-400" />
          <span>固定角色参考图（单人独立图最佳）</span>
        </span>
        <div className="flex items-center gap-1">
          <span
            className={`text-[10px] px-1.5 py-0.5 rounded border ${
              kontextReady
                ? 'text-emerald-300 border-emerald-500/35 bg-emerald-500/10'
                : 'text-slate-400 border-slate-700 bg-slate-900'
            }`}
            title={
              kontextReady
                ? 'Windows FLUX.1 Kontext 多角色隔离链已就绪'
                : 'Windows 放好 FLUX.1 Kontext 权重后自动解锁'
            }
          >
            {kontextReady ? 'Kontext 就绪' : '待配 Kontext'}
          </span>
          <span
            className={`text-[10px] px-1.5 py-0.5 rounded border ${
              h3Ref2vReady
                ? 'text-indigo-200 border-indigo-400/40 bg-indigo-500/15'
                : 'text-slate-500 border-slate-800 bg-slate-950'
            }`}
            title={
              h3Ref2vReady
                ? 'Windows MiniMax H3 Ref2VA 已就绪，支持跳过首帧直接多图参考生视频'
                : '将 minimax_h3_ref2va_pruned_int8_convrot.safetensors 放入 diffusion_models 后自动点亮'
            }
          >
            {h3Ref2vReady ? 'H3 Ref2V 就绪' : 'Ref2V 待载入'}
          </span>
        </div>
      </div>

      {/* 从演员库快速选角 */}
      <div className="space-y-1.5">
        <div className="flex items-center justify-between">
          <span className="text-[11px] font-medium text-amber-200">从演员库快速选角</span>
          {onOpenAssetLibrary ? (
            <button
              type="button"
              onClick={onOpenAssetLibrary}
              className="text-[10px] text-slate-400 hover:text-amber-200 cursor-pointer"
            >
              管理演员库 →
            </button>
          ) : null}
        </div>
        {actors.length > 0 ? (
          <div className="flex flex-wrap gap-1">
            {['全部', ...Array.from(new Set(actors.map((a) => a.genre || '未分类')))].map((g) => (
              <button
                key={g}
                type="button"
                onClick={() => setCastGenre(g)}
                className={`rounded-full px-2 py-0.5 text-[10px] border cursor-pointer ${
                  castGenre === g
                    ? 'border-amber-400/60 bg-amber-500/15 text-amber-100'
                    : 'border-slate-700 text-slate-500 hover:text-slate-300'
                }`}
              >
                {g}
              </button>
            ))}
          </div>
        ) : null}
        {actors.length > 0 ? (
          <div className="flex flex-wrap gap-1.5">
            {actors
              .filter((a) => castGenre === '全部' || (a.genre || '未分类') === castGenre || refImages.some((r) => r.actorId === a.id))
              .map((a) => {
              const mounted = refImages.some(
                (r) => r.actorId === a.id || (a.imageFilename && r.filename === a.imageFilename)
              );
              const disabled = !a.imageUrl || (!mounted && refImages.length >= 5);
              return (
                <button
                  key={a.id}
                  type="button"
                  disabled={disabled}
                  onClick={() => onToggleActor?.(a)}
                  title={`${a.name}${a.persona ? `：${a.persona}` : ''}${mounted ? '（点击移出本项目）' : ''}`}
                  className={`inline-flex items-center gap-1.5 rounded-full border pl-0.5 pr-2 py-0.5 text-[11px] transition-colors cursor-pointer disabled:opacity-40 disabled:cursor-not-allowed ${
                    mounted
                      ? 'border-emerald-400/60 bg-emerald-500/15 text-emerald-100'
                      : 'border-slate-700 bg-[#090d14] text-slate-300 hover:border-amber-400/50'
                  }`}
                >
                  {a.imageUrl ? (
                    <img src={a.imageUrl} alt={a.name} className="w-5 h-5 rounded-full object-cover" />
                  ) : (
                    <span className="w-5 h-5 rounded-full bg-slate-800" />
                  )}
                  <span>{a.name}</span>
                  {a.hasVoice ? <Volume2 className="w-2.5 h-2.5 text-emerald-400" /> : null}
                  {mounted ? <Check className="w-3 h-3 text-emerald-300" /> : null}
                </button>
              );
            })}
          </div>
        ) : (
          <p className="text-[10px] text-slate-500">演员库为空，可在顶栏「🎭 剧组资产库」新建演员</p>
        )}
      </div>

      <input
        ref={refInputRef}
        type="file"
        accept=".png,.jpg,.jpeg,.webp"
        className="hidden"
        onChange={(e) => {
          const file = e.target.files?.[0];
          if (file) onUploadRefImage?.(file);
          e.target.value = '';
        }}
      />

      <input
        ref={voiceInputRef}
        type="file"
        accept=".wav,.mp3,.m4a,.ogg,.flac,.mp4,.mov,.mkv,.webm"
        className="hidden"
        onChange={(e) => {
          const file = e.target.files?.[0];
          const target = voiceTargetRef.current;
          if (file && target !== null && target !== undefined) {
            onBindRefVoice?.(target, file, { start: sliceStart, duration: sliceDuration });
          }
          voiceTargetRef.current = null;
          e.target.value = '';
        }}
      />

      {refImages.length > 0 ? (
        <div className="space-y-2">
          <div className="grid grid-cols-3 gap-2">
            {refImages.map((ref, idx) => {
              const key = String(ref.id || idx);
              const isBinding = bindingVoiceKey === key;
              const isPlaying = playingVoiceKey === key;
              return (
                <div
                  key={ref.id || ref.filename || idx}
                  className="group relative rounded-lg border border-slate-700/80 bg-[#090d14] overflow-hidden flex flex-col"
                >
                  <div className="relative aspect-square overflow-hidden bg-black">
                    <img
                      src={`/results/${encodeURIComponent(ref.filename)}`}
                      alt={ref.name || `角色${idx + 1}`}
                      className="w-full h-full object-cover"
                    />
                    <span className="absolute top-1 left-1 rounded bg-slate-950/85 border border-emerald-500/35 px-1 py-0.2 text-[9px] font-mono text-emerald-300">
                      #{idx + 1}
                    </span>
                    {ref.audioFilename ? (
                      <span
                        title="已绑定角色参考原声"
                        className="absolute bottom-1 right-1 rounded bg-emerald-950/90 border border-emerald-400/45 px-1 py-0.2 text-[9px] text-emerald-200 inline-flex items-center gap-0.5"
                      >
                        <Volume2 className="w-2.5 h-2.5 text-emerald-300" />
                        <span>原声</span>
                      </span>
                    ) : null}
                  </div>
                  <input
                    type="text"
                    value={ref.name || ''}
                    onChange={(e) => onRenameRefImage?.(ref.id || idx, e.target.value)}
                    placeholder={`角色${idx + 1}（如：老白）`}
                    className="w-full bg-[#0c121e] px-1.5 py-1 text-[10px] text-slate-200 text-center border-t border-slate-800 focus:outline-none focus:text-white"
                  />
                  {onBindRefVoice ? (
                    ref.audioFilename ? (
                      <div className="flex items-center justify-between gap-0.5 bg-emerald-950/35 border-t border-emerald-500/25 px-1.5 py-1">
                        <button
                          type="button"
                          onClick={() => togglePlayRefVoice(key, ref.audioFilename)}
                          title="试听已截取降噪的角色原声样本"
                          className="inline-flex items-center gap-1 text-[10px] font-medium text-emerald-200 hover:text-white truncate cursor-pointer"
                        >
                          {isPlaying ? (
                            <Square className="w-2.5 h-2.5 fill-current text-emerald-300 shrink-0" />
                          ) : (
                            <Play className="w-2.5 h-2.5 fill-current text-emerald-300 shrink-0" />
                          )}
                          <span className="tabular-nums">
                            {ref.audioDuration ? `${ref.audioDuration}s` : '试听'}
                          </span>
                        </button>
                        <div className="flex items-center gap-0.5 shrink-0">
                          <button
                            type="button"
                            onClick={() => {
                              voiceTargetRef.current = ref.id || idx;
                              voiceInputRef.current?.click();
                            }}
                            title="重新上传替换原声"
                            className="rounded p-0.5 text-emerald-300/80 hover:text-white cursor-pointer"
                          >
                            <Upload className="w-2.5 h-2.5" />
                          </button>
                          <button
                            type="button"
                            onClick={() => onClearRefVoice?.(ref.id || idx)}
                            title="解绑该角色原声"
                            className="rounded p-0.5 text-slate-400 hover:text-rose-300 cursor-pointer"
                          >
                            <X className="w-2.5 h-2.5" />
                          </button>
                        </div>
                      </div>
                    ) : (
                      <button
                        type="button"
                        disabled={Boolean(bindingVoiceKey)}
                        onClick={() => {
                          voiceTargetRef.current = ref.id || idx;
                          voiceInputRef.current?.click();
                        }}
                        title="上传 5~15 秒单人干声音频或视频片段，自动降噪提取为 H3 角色原声"
                        className="w-full inline-flex items-center justify-center gap-1 bg-[#090d14] hover:bg-indigo-500/15 border-t border-slate-800 py-1 text-[10px] text-slate-400 hover:text-indigo-200 disabled:opacity-45 transition-colors cursor-pointer"
                      >
                        {isBinding ? (
                          <>
                            <Loader2 className="w-2.5 h-2.5 animate-spin text-indigo-400" />
                            <span>降噪截取…</span>
                          </>
                        ) : (
                          <>
                            <Mic className="w-2.5 h-2.5 text-indigo-400" />
                            <span>绑原声</span>
                          </>
                        )}
                      </button>
                    )
                  ) : null}
                  <button
                    type="button"
                    onClick={() => onRemoveRefImage?.(ref.id || idx)}
                    title="移除参考图"
                    className="opacity-0 group-hover:opacity-100 absolute top-1 right-1 rounded-full bg-slate-950/85 border border-white/15 p-0.5 text-slate-300 hover:text-rose-300 cursor-pointer transition-opacity"
                  >
                    <X className="w-3 h-3" />
                  </button>
                </div>
              );
            })}
            {refImages.length < 5 ? (
              <button
                type="button"
                onClick={() => refInputRef.current?.click()}
                className="aspect-square rounded-lg border border-dashed border-slate-700/80 hover:border-emerald-500/60 bg-[#090d14]/60 flex flex-col items-center justify-center gap-1 text-[10px] text-slate-400 hover:text-emerald-300 transition-colors cursor-pointer"
              >
                <Upload className="w-3.5 h-3.5" />
                <span>再传一张</span>
              </button>
            ) : null}
          </div>

          {onBindRefVoice ? (
            <div className="flex items-center justify-between gap-1.5 rounded-lg border border-slate-800/90 bg-[#090d14]/80 px-2 py-1 text-[10px] text-slate-400">
              <span>原声切片：从第</span>
              <input
                type="number"
                min={0}
                step={0.5}
                value={sliceStart}
                onChange={(e) => setSliceStart(Math.max(0, Number(e.target.value) || 0))}
                className="w-12 rounded border border-slate-700/80 bg-[#0c121e] px-1 py-0.5 text-center tabular-nums text-slate-200 focus:outline-none focus:border-indigo-500"
              />
              <span>秒起截</span>
              <input
                type="number"
                min={3}
                max={20}
                step={1}
                value={sliceDuration}
                onChange={(e) =>
                  setSliceDuration(Math.max(3, Math.min(20, Number(e.target.value) || 10)))
                }
                className="w-10 rounded border border-slate-700/80 bg-[#0c121e] px-1 py-0.5 text-center tabular-nums text-slate-200 focus:outline-none focus:border-indigo-500"
              />
              <span>秒 · 支持音/视频自动降噪</span>
            </div>
          ) : null}
        </div>
      ) : (
        <button
          type="button"
          onClick={() => refInputRef.current?.click()}
          className="w-full inline-flex items-center justify-center gap-1.5 rounded-lg border border-dashed border-slate-700/80 hover:border-emerald-500/60 bg-[#090d14]/60 py-2 text-xs text-slate-400 hover:text-emerald-200 transition-colors cursor-pointer"
        >
          <Upload className="w-3.5 h-3.5 text-emerald-400" />
          <span>上传单人角色参考图（最多 5 张）</span>
        </button>
      )}
      <p className="text-[10px] text-slate-500 leading-relaxed">
        建议每人单独上传 1 张清晰半身照并改名（如「老白」「小粉」）。挂载后点击上方「AI 一键生成分镜」，AI 将自动按槽位编排动态姿势，不再用文字瞎编外貌。
      </p>
    </div>
  );
}
