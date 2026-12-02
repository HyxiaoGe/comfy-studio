import { useEffect, useRef, useState } from 'react';
import {
  ArrowLeft,
  ArrowRight,
  Check,
  Cloud,
  Cpu,
  LayoutGrid,
  LayoutList,
  Loader2,
  Mic,
  Plus,
  RefreshCw,
  Sparkles,
  UserCheck,
  Volume2,
  VolumeX,
} from 'lucide-react';
import { DEFAULT_TTS_VOICES } from '../data/presets';
import { hasNativeVoice, isH3NativeSpeech, isVoiced, needsTts } from '../data/tts';
import SegmentedControl from './ui/SegmentedControl';
import SelectDropdown from './ui/SelectDropdown';
import ShotCard from './ShotCard';

export default function StepTwoProduction({
  shots,
  aspect,
  mode,
  dialogueMode = 'narration',
  viewMode,
  onViewModeChange,
  ttsVoice,
  onTtsVoiceChange,
  ttsVoices,
  ttsConfigured,
  ttsProvider,
  generatingTts,
  ttsBusyUid,
  onGenerateTtsAll,
  onGenerateTtsMissing,
  onGenerateTtsSingle,
  batchRunning,
  gpuProgress,
  onProduceMissing,
  onProduceAll,
  readyCount,
  ttsCount,
  onAddShot,
  onChangePrompt,
  onChangeVideoPrompt,
  onChangeDialogue,
  onChangeNarration,
  onChangeMotion,
  onChangeDuration,
  onChangeSceneZh,
  onCompileShot,
  compilingUids = [],
  llmConfigured = false,
  renderShotFooter,
  onMoveUp,
  onMoveDown,
  onDuplicate,
  onDelete,
  onReroll,
  onUploadImage,
  onPreview,
  onPrevStep,
  onNextStep,
  onBlockedNextStep,
  videoWorkflowLoaded = false,
  kontextReady = false,
  h3Ref2vReady = false,
  refImages = [],
  imageEngine = 'sdxl',
  onImageEngineChange,
  cloudVideoConfigured = false,
  cloudVideoModels = [],
  videoProvider = 'local',
  onVideoProviderChange,
  cloudVideoModel = 'wan2.6-i2v-flash',
  onCloudVideoModelChange,
  cloudKeepAudio = false,
  onCloudKeepAudioChange,
  onGenerateVideoSingle,
  onGenerateRefVideoSingle,
  onGenerateCloudVideoSingle,
  onToggleUseVideo,
}) {
  const [highlightPrimary, setHighlightPrimary] = useState(false);
  const highlightTimerRef = useRef(null);

  useEffect(() => {
    return () => {
      if (highlightTimerRef.current) clearTimeout(highlightTimerRef.current);
    };
  }, []);

  const isVideoMode = mode === 'video';
  const h3NativeSpeech = isH3NativeSpeech(mode, videoProvider);
  const boundVoiceCount = refImages.filter((r) => Boolean(r.audioFilename)).length;
  const dialogueShots = shots.filter((s) => Boolean((s.dialogue || '').trim()));
  const promptShots = shots.filter(
    (s) =>
      (s.prompt || '').trim().length > 0 ||
      (s.videoPrompt || '').trim().length > 0 ||
      (s.dialogue || '').trim().length > 0 ||
      (s.sceneZh || '').trim().length > 0
  );
  const narrShots = shots.filter((s) => (s.narration || '').trim().length > 0);
  const ttsTargetShots = shots.filter((s) => needsTts(s, h3NativeSpeech));
  const missingTtsCount = shots.filter((s) => needsTts(s, h3NativeSpeech) && !s.ttsFilename).length;
  const voiceTargetShots = shots.filter((s) => (s.narration || '').trim() || hasNativeVoice(s, h3NativeSpeech));
  const voicedCount = shots.filter((s) => isVoiced(s, h3NativeSpeech)).length;
  const isShotMediaReady = (s) => (isVideoMode ? Boolean(s.videoFilename) : Boolean(s.filename || s.videoFilename));
  const missingMediaCount = promptShots.filter((s) => !isShotMediaReady(s)).length;
  const videoReadyCount = shots.filter((s) => Boolean(s.videoFilename)).length;
  const allReady = shots.length > 0 && missingMediaCount === 0 && (missingTtsCount === 0 || !ttsConfigured);
  const isProducing = generatingTts || batchRunning;
  const nextBlocked = readyCount === 0;
  const providerLabel = ttsProvider === 'doubao' ? '豆包' : '百炼';

  const primaryDisabled =
    isProducing ||
    (promptShots.length === 0 && narrShots.length === 0) ||
    (isVideoMode && videoProvider === 'local' && !videoWorkflowLoaded) ||
    (isVideoMode && videoProvider === 'local_r2v' && (!h3Ref2vReady || refImages.length === 0)) ||
    (isVideoMode && videoProvider === 'bailian' && !cloudVideoConfigured);

  const defaultVerb = isVideoMode
    ? videoProvider === 'bailian'
      ? '云端视频'
      : videoProvider === 'local_r2v'
      ? '参考直出视频'
      : '动态视频'
    : '分镜图';
  let primaryLabel =
    h3NativeSpeech && dialogueShots.length > 0 && missingTtsCount === 0
      ? `一键生成原声对白${defaultVerb}`
      : missingTtsCount > 0 && ttsConfigured
      ? `一键生成配音与${defaultVerb}`
      : `批量生成${defaultVerb}`;
  let primaryTitle = ttsConfigured
    ? `自动使用${providerLabel}补全缺失配音，并生成${defaultVerb}`
    : `未配置 TTS Key，将直接生成${defaultVerb}`;
  let primaryHandler = onProduceMissing;

  if (generatingTts) {
    primaryLabel = '正在合成配音…';
  } else if (batchRunning) {
    primaryLabel = `${gpuProgress?.text || (isVideoMode ? '正在生成 AI 视频' : '正在绘制分镜图')} (${readyCount}/${shots.length})`;
  } else if (missingMediaCount > 0 && readyCount > 0) {
    primaryLabel =
      missingTtsCount > 0 && ttsConfigured
        ? `补全配音与缺${isVideoMode ? '视频' : '图'} (${missingMediaCount} 镜)`
        : `一键补全缺${isVideoMode ? '视频' : '图'} (${missingMediaCount} 镜)`;
    primaryTitle = `仅生成缺失配音与尚未完成${defaultVerb}的镜头，不覆盖已有成果`;
    primaryHandler = onProduceMissing;
  } else if (missingMediaCount === 0 && promptShots.length > 0 && missingTtsCount > 0 && ttsConfigured) {
    primaryLabel = `一键补全缺失配音 (${missingTtsCount} 条)`;
    primaryTitle = `${defaultVerb}已全部就绪，补全剩余 ${missingTtsCount} 条旁白配音`;
    primaryHandler = onGenerateTtsMissing;
  }

  const handleNextClick = () => {
    if (!nextBlocked) {
      onNextStep();
      return;
    }
    const msg = isProducing
      ? `正在生成配音与${defaultVerb}，请等待至少 1 镜完成后再进入下一步`
      : `请先点击左侧「${primaryLabel}」，至少生成 1 镜后再进入下一步`;
    onBlockedNextStep?.(msg);
    setHighlightPrimary(true);
    if (highlightTimerRef.current) clearTimeout(highlightTimerRef.current);
    highlightTimerRef.current = setTimeout(() => setHighlightPrimary(false), 2400);
  };

  return (
    <main className="max-w-[1560px] mx-auto px-4 lg:px-6 py-5 space-y-4">
      {/* Sticky Unified Production Action Bar */}
      <div className="sticky top-[64px] z-30 rounded-2xl border border-slate-800/90 bg-[#111827]/95 backdrop-blur-md p-3.5 shadow-lg shadow-black/30 flex items-center justify-between gap-3 flex-wrap">
        <div className="flex items-center gap-2 flex-wrap">
          {/* Voice selector + Unified Produce CTA */}
          <div
            className={`flex items-center gap-2 rounded-xl border px-2.5 py-1.5 flex-wrap transition-all ${
              highlightPrimary
                ? 'border-amber-400/90 bg-amber-500/15 ring-2 ring-amber-400/70'
                : 'border-blue-500/25 bg-blue-500/5'
            }`}
          >
            <div className="flex items-center gap-1.5">
              <Mic className="w-3.5 h-3.5 text-cyan-400 shrink-0" />
              <SelectDropdown
                size="sm"
                className="w-[152px]"
                value={ttsVoice}
                onChange={onTtsVoiceChange}
                options={ttsVoices?.length ? ttsVoices : DEFAULT_TTS_VOICES}
              />
            </div>

            {allReady && !isProducing ? (
              <div className="flex items-center gap-1.5">
                <span className="inline-flex items-center gap-1.5 rounded-lg border border-emerald-500/35 bg-emerald-500/15 px-3 py-1.5 text-xs font-semibold text-emerald-200">
                  <Check className="w-3.5 h-3.5 text-emerald-400" />
                  <span>{isVideoMode ? '配音与动态视频已就绪' : '配音与分镜图已就绪'}</span>
                </span>
                <button
                  type="button"
                  onClick={onProduceAll}
                  disabled={primaryDisabled}
                  title={`重新按当前设定全量重生成全部${defaultVerb}`}
                  className="inline-flex items-center gap-1 rounded-lg border border-slate-700/80 bg-[#0c121e] hover:bg-slate-800 disabled:opacity-45 px-2.5 py-1.5 text-xs font-medium text-slate-200 transition-colors cursor-pointer"
                >
                  <RefreshCw className="w-3.5 h-3.5 text-blue-400" />
                  <span>{isVideoMode ? '全量重拍' : '全量重绘'}</span>
                </button>
              </div>
            ) : (
              <button
                type="button"
                onClick={primaryHandler}
                disabled={primaryDisabled}
                title={primaryTitle}
                className="inline-flex items-center gap-1.5 rounded-lg bg-gradient-to-r from-blue-600 to-indigo-600 hover:from-blue-500 hover:to-indigo-500 disabled:opacity-45 disabled:cursor-not-allowed px-3.5 py-1.5 text-xs font-semibold text-white shadow-sm shadow-blue-950/50 transition-all cursor-pointer"
              >
                {isProducing ? (
                  <Loader2 className="w-3.5 h-3.5 animate-spin" />
                ) : (
                  <Sparkles className="w-3.5 h-3.5" />
                )}
                <span>{primaryLabel}</span>
              </button>
            )}

            {/* Standalone Voice Re-dub (handy when swapping voice without redrawing images) */}
            <button
              type="button"
              onClick={onGenerateTtsAll}
              disabled={isProducing || !ttsConfigured || ttsTargetShots.length === 0}
              title={
                ttsConfigured
                  ? `仅使用 ${providerLabel} (${ttsVoice}) 重新合成全部旁白配音，不重绘图片`
                  : '未配置 TTS Key'
              }
              className="inline-flex items-center gap-1 rounded-lg border border-cyan-500/30 bg-cyan-500/10 hover:bg-cyan-500/20 disabled:opacity-40 disabled:cursor-not-allowed px-2.5 py-1.5 text-xs font-medium text-cyan-200 transition-colors cursor-pointer"
            >
              <Volume2 className="w-3.5 h-3.5" />
              <span>{ttsCount > 0 ? '重配全部语音' : '仅配音'}</span>
            </button>

            {readyCount > 0 && missingMediaCount > 0 && !isProducing ? (
              <button
                type="button"
                onClick={onProduceAll}
                disabled={primaryDisabled}
                title={`按当前设定全量重新生成所有${defaultVerb}`}
                className="inline-flex items-center gap-1 rounded-lg border border-slate-700/80 bg-[#0c121e] hover:bg-slate-800 disabled:opacity-40 px-2.5 py-1.5 text-xs font-medium text-slate-300 transition-colors cursor-pointer"
              >
                <RefreshCw className="w-3 h-3 text-slate-400" />
                <span>{isVideoMode ? '全量重拍' : '全量重绘'}</span>
              </button>
            ) : null}
          </div>

          <span className="hidden xl:inline-flex items-center gap-2 text-xs text-slate-400 tabular-nums pl-1">
            <span>
              配音 <strong className="text-cyan-300 font-semibold">{voicedCount}</strong>/
              {voiceTargetShots.length || shots.length}
            </span>
            <span className="text-slate-700">·</span>
            <span>
              {isVideoMode ? '视频' : '出图'}{' '}
              <strong className="text-blue-300 font-semibold">{readyCount}</strong>/{shots.length}
            </span>
            {!isVideoMode && videoReadyCount > 0 ? (
              <>
                <span className="text-slate-700">·</span>
                <span className="text-indigo-300">AI 视频 {videoReadyCount}</span>
              </>
            ) : null}
            <span className="text-slate-700">·</span>
            <span className="text-slate-500">
              {aspect.width}×{aspect.height}
            </span>
          </span>

          {!isVideoMode && refImages.length > 0 ? (
            <SegmentedControl
              size="xs"
              variant="subtle"
              value={imageEngine}
              onChange={(val) => {
                if (val === 'kontext' && !kontextReady) return;
                onImageEngineChange?.(val);
              }}
              options={[
                { value: 'sdxl', label: 'SDXL', icon: Cpu, title: '本地 Juggernaut / SDXL 出图' },
                {
                  value: 'kontext',
                  label: kontextReady ? `Kontext (${refImages.length}图)` : 'Kontext (未就绪)',
                  icon: UserCheck,
                  title: kontextReady
                    ? '使用 FLUX.1 Kontext 多角色独立潜空间锁脸出图'
                    : 'Windows 放好 FLUX.1 Kontext 权重后自动解锁',
                },
              ]}
            />
          ) : null}

          {isVideoMode && (cloudVideoConfigured || refImages.length > 0) ? (
            <div className="flex items-center gap-1.5 flex-wrap">
              <SegmentedControl
                size="xs"
                variant="subtle"
                value={videoProvider}
                onChange={(val) => {
                  if (val === 'local_r2v' && !h3Ref2vReady) return;
                  onVideoProviderChange?.(val);
                }}
                options={[
                  { value: 'local', label: '本地 H3 (免费)', icon: Cpu, title: 'Windows RTX 3060 免费本地生成' },
                  ...(refImages.length > 0
                    ? [
                        {
                          value: 'local_r2v',
                          label: h3Ref2vReady
                            ? `H3 参考直出 (${refImages.length}图${boundVoiceCount > 0 ? `·${boundVoiceCount}声` : ''})`
                            : 'H3 参考 (待载入)',
                          icon: UserCheck,
                          title: h3Ref2vReady
                            ? '跳过静态首帧，直接将单人参考图与角色原声喂给 MiniMax H3 Ref2VA 一步直出原声口型视频'
                            : 'Windows 下载好 minimax_h3_ref2va_pruned_int8_convrot.safetensors 并按 R 刷新后自动解锁',
                        },
                      ]
                    : []),
                  ...(cloudVideoConfigured
                    ? [
                        {
                          value: 'bailian',
                          label: '百炼万相 (云端)',
                          icon: Cloud,
                          title: '阿里云百炼 API（无声 720P 仅 0.15元/秒）',
                        },
                      ]
                    : []),
                ]}
              />
              {videoProvider === 'bailian' && cloudVideoModels.length > 0 ? (
                <SelectDropdown
                  size="sm"
                  className="w-[178px]"
                  value={cloudVideoModel}
                  onChange={onCloudVideoModelChange}
                  options={cloudVideoModels}
                />
              ) : null}
            </div>
          ) : null}

          {cloudVideoConfigured && (!isVideoMode || videoProvider === 'bailian') ? (
            <button
              type="button"
              onClick={() => onCloudKeepAudioChange?.(!cloudKeepAudio)}
              title={
                cloudKeepAudio
                  ? '当前开启万相原生音频（720P 约 0.30元/秒）。点击切换为无声模式可立省 50% 费用'
                  : '当前为万相无声省钱模式（720P 仅 0.15元/秒，比有声省一半，推荐搭配上方 TTS 旁白）'
              }
              className={`inline-flex items-center gap-1 rounded-lg border px-2 py-1 text-[11px] font-medium transition-colors cursor-pointer ${
                cloudKeepAudio
                  ? 'border-amber-500/40 bg-amber-500/15 text-amber-200 hover:bg-amber-500/25'
                  : 'border-emerald-500/35 bg-emerald-500/10 text-emerald-200 hover:bg-emerald-500/20'
              }`}
            >
              {cloudKeepAudio ? (
                <>
                  <Volume2 className="w-3 h-3 text-amber-300" />
                  <span>万相有声</span>
                </>
              ) : (
                <>
                  <VolumeX className="w-3 h-3 text-emerald-300" />
                  <span>万相无声·省50%</span>
                </>
              )}
            </button>
          ) : null}
        </div>

        {/* Right: View toggle + Navigation */}
        <div className="flex items-center gap-2 flex-wrap">
          <SegmentedControl
            size="xs"
            variant="subtle"
            value={viewMode}
            onChange={onViewModeChange}
            options={[
              { value: 'list', label: '精编', icon: LayoutList, title: '精编详情视图' },
              { value: 'grid', label: '故事板', icon: LayoutGrid, title: '故事板网格视图' },
            ]}
          />

          <button
            type="button"
            onClick={onAddShot}
            disabled={isProducing}
            className="inline-flex items-center gap-1 rounded-lg border border-slate-700/80 bg-[#0c121e] hover:bg-slate-800 disabled:opacity-40 px-2.5 py-1.5 text-xs font-medium text-slate-200 transition-colors cursor-pointer"
          >
            <Plus className="w-3.5 h-3.5 text-blue-400" />
            <span>加镜</span>
          </button>

          <button
            type="button"
            onClick={onPrevStep}
            className="inline-flex items-center gap-1 rounded-lg border border-slate-700/80 bg-[#0c121e] hover:bg-slate-800 px-2.5 py-1.5 text-xs font-medium text-slate-300 transition-colors cursor-pointer"
          >
            <ArrowLeft className="w-3.5 h-3.5" />
            <span>改剧本</span>
          </button>

          <button
            type="button"
            onClick={handleNextClick}
            aria-disabled={nextBlocked}
            title={
              nextBlocked
                ? isProducing
                  ? `正在生成${defaultVerb}，请等待至少 1 镜就绪`
                  : `请先点击左侧「${primaryLabel}」`
                : '进入 Step 3：成片合成与导出'
            }
            className={`inline-flex items-center gap-1.5 rounded-xl px-3.5 py-2 text-xs font-semibold transition-all ${
              nextBlocked
                ? 'border border-slate-700/80 bg-[#0c121e]/80 text-slate-400 hover:border-amber-500/45 hover:text-amber-200 cursor-not-allowed'
                : 'bg-gradient-to-r from-sky-600 to-teal-600 hover:from-sky-500 hover:to-teal-500 text-white shadow-md shadow-teal-950/40 cursor-pointer'
            }`}
          >
            <span>{isVideoMode ? '下一步：剪辑与成片' : '下一步：运镜与成片'}</span>
            <ArrowRight className="w-3.5 h-3.5" />
          </button>
        </div>
      </div>

      {/* Full-Width Storyboard Workspace */}
      <div
        className={
          viewMode === 'grid'
            ? 'grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4 gap-4'
            : 'flex flex-col gap-3'
        }
      >
        {shots.map((shot, idx) => (
          <ShotCard
            key={shot.uid}
            shot={shot}
            index={idx}
            total={shots.length}
            aspect={aspect}
            mode={mode}
            dialogueMode={dialogueMode}
            imageEngine={imageEngine}
            viewMode={viewMode}
            batchRunning={batchRunning}
            ttsBusy={generatingTts || ttsBusyUid === shot.uid}
            videoWorkflowLoaded={videoWorkflowLoaded}
            h3Ref2vReady={h3Ref2vReady}
            refCount={refImages.length}
            boundVoiceCount={boundVoiceCount}
            refImages={refImages}
            cloudVideoConfigured={cloudVideoConfigured}
            cloudKeepAudio={cloudKeepAudio}
            onChangePrompt={(val) => onChangePrompt(shot.uid, val)}
            onChangeVideoPrompt={(val) => onChangeVideoPrompt?.(shot.uid, val)}
            onChangeDialogue={(val) => onChangeDialogue?.(shot.uid, val)}
            onChangeNarration={(val) => onChangeNarration(shot.uid, val)}
            onChangeMotion={(val) => onChangeMotion(shot.uid, val)}
            onChangeDuration={(val) => onChangeDuration(shot.uid, val)}
            onChangeSceneZh={(val) => onChangeSceneZh?.(shot.uid, val)}
            onRecompile={onCompileShot ? () => onCompileShot(shot.uid, 'compile') : null}
            onExtractZh={onCompileShot ? () => onCompileShot(shot.uid, 'extract_zh') : null}
            compiling={compilingUids.includes(shot.uid)}
            llmConfigured={llmConfigured}
            footer={renderShotFooter && viewMode !== 'grid' ? renderShotFooter(shot, idx) : null}
            onMoveUp={() => onMoveUp(idx)}
            onMoveDown={() => onMoveDown(idx)}
            onDuplicate={() => onDuplicate(idx, shot)}
            onDelete={() => onDelete(shot.uid)}
            onReroll={() => onReroll(shot.uid)}
            onGenerateVideo={(useFirstFrame) => onGenerateVideoSingle?.(shot.uid, useFirstFrame)}
            onGenerateRefVideo={() => onGenerateRefVideoSingle?.(shot.uid)}
            onGenerateCloudVideo={(useFirstFrame) => onGenerateCloudVideoSingle?.(shot.uid, useFirstFrame)}
            onToggleUseVideo={(val) => onToggleUseVideo?.(shot.uid, val)}
            onGenerateTts={() => onGenerateTtsSingle(shot.uid)}
            onUploadImage={(file) => onUploadImage(shot.uid, file)}
            onPreview={onPreview}
          />
        ))}
      </div>
    </main>
  );
}
