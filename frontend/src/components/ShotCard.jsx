// 第二步的分镜卡：网格视图见 shot/ShotGridCard，详情视图由左侧媒体区 + 右侧编辑区组成
import { useRef } from 'react';
import { Film, Loader2, Mic, MoveLeft, MoveRight, Pause, Play, Square, ZoomIn, ZoomOut } from 'lucide-react';
import { DURATION_OPTIONS, MOTION_OPTIONS } from '../data/presets';
import SelectDropdown from './ui/SelectDropdown';
import SegmentedControl from './ui/SegmentedControl';
import ShotZhEditor from './ShotZhEditor';
import ShotGenerateButtons from './shot/ShotGenerateButtons';
import ShotGridCard from './shot/ShotGridCard';
import ShotMediaPreview from './shot/ShotMediaPreview';
import ShotToolbar from './shot/ShotToolbar';
import { shotNo, useShotMedia } from './shot/useShotMedia';
import { useTtsPlayer } from './shot/useTtsPlayer';

const MOTION_ICONS = { ZoomIn, ZoomOut, MoveRight, MoveLeft, Pause };

export default function ShotCard({
  shot,
  index,
  total,
  aspect,
  mode,
  dialogueMode = 'narration',
  imageEngine = 'sdxl',
  viewMode = 'list',
  batchRunning,
  ttsBusy,
  videoWorkflowLoaded = false,
  h3Ref2vReady = false,
  refCount = 0,
  boundVoiceCount = 0,
  refImages = [],
  cloudVideoConfigured = false,
  cloudKeepAudio = false,
  onChangePrompt,
  onChangeVideoPrompt,
  onChangeDialogue,
  onChangeNarration,
  onChangeMotion,
  onChangeDuration,
  onChangeSceneZh,
  onRecompile,
  onExtractZh,
  compiling = false,
  llmConfigured = false,
  footer = null,
  onMoveUp,
  onMoveDown,
  onDuplicate,
  onDelete,
  onReroll,
  onGenerateVideo,
  onGenerateRefVideo,
  onGenerateCloudVideo,
  onToggleUseVideo,
  onGenerateTts,
  onUploadImage,
  onPreview,
}) {
  const imgInputRef = useRef(null);
  const media = useShotMedia(shot);
  const tts = useTtsPlayer(shot.ttsFilename);
  const pickImage = () => imgInputRef.current?.click();

  const fileInputEl = (
    <input
      ref={imgInputRef}
      type="file"
      accept=".png,.jpg,.jpeg,.webp"
      className="hidden"
      onChange={(e) => {
        const file = e.target.files?.[0];
        if (file) onUploadImage(file);
        e.target.value = '';
      }}
    />
  );

  if (viewMode === 'grid') {
    return (
      <ShotGridCard
        shot={shot}
        index={index}
        aspect={aspect}
        mode={mode}
        imageEngine={imageEngine}
        videoWorkflowLoaded={videoWorkflowLoaded}
        media={media}
        tts={tts}
        fileInputEl={fileInputEl}
        onPickImage={pickImage}
        onPreview={onPreview}
        onReroll={onReroll}
        onGenerateVideo={onGenerateVideo}
        onToggleUseVideo={onToggleUseVideo}
      />
    );
  }

  const { statusInfo, showingVideo } = media;
  return (
    <article className="group rounded-2xl border border-slate-800/90 hover:border-slate-700 bg-[#111827]/90 p-3.5 grid grid-cols-1 md:grid-cols-[236px_minmax(0,1fr)] gap-4 transition-colors shadow-md shadow-black/25">
      {fileInputEl}

      <ShotMediaPreview
        shot={shot}
        index={index}
        aspect={aspect}
        mode={mode}
        imageEngine={imageEngine}
        media={media}
        onPickImage={pickImage}
        onPreview={onPreview}
        onToggleUseVideo={onToggleUseVideo}
      />

      <div className="flex flex-col gap-2.5 min-w-0">
        <div className="flex items-center justify-between gap-2 flex-wrap">
          <div className="flex items-center gap-2">
            <span className="rounded-md bg-blue-500/15 border border-blue-500/30 px-2 py-0.5 text-xs font-mono font-bold text-blue-300">
              #{shotNo(index)}
            </span>
            <span className={`rounded-full border px-2.5 py-0.5 text-[11px] font-medium ${statusInfo.cls}`}>
              {statusInfo.label}
            </span>
            {shot.seed != null ? (
              <span className="hidden sm:inline text-[11px] text-slate-500 tabular-nums">seed {shot.seed}</span>
            ) : null}
          </div>
          <ShotToolbar
            index={index}
            total={total}
            batchRunning={batchRunning}
            onMoveUp={onMoveUp}
            onMoveDown={onMoveDown}
            onDuplicate={onDuplicate}
            onDelete={onDelete}
          />
        </div>

        <ShotZhEditor
          shot={shot}
          refImages={refImages}
          dialogueMode={
            dialogueMode === 'narration' && mode === 'video' && boundVoiceCount > 0 ? 'dialogue_en' : dialogueMode
          }
          isVideoMode={mode === 'video'}
          showTiming={false}
          llmConfigured={llmConfigured}
          compiling={compiling}
          videoPromptEnabled={Boolean(videoWorkflowLoaded || cloudVideoConfigured)}
          onChangeSceneZh={onChangeSceneZh}
          onChangeDialogue={onChangeDialogue}
          onChangeNarration={onChangeNarration}
          onChangeDuration={onChangeDuration}
          onChangePrompt={onChangePrompt}
          onChangeVideoPrompt={onChangeVideoPrompt}
          onRecompile={onRecompile}
          onExtractZh={onExtractZh}
          narrationAddon={
            <div className="flex items-center gap-1.5">
              {(shot.dialogue || '').trim() && mode === 'video' && !shot.ttsFilename ? (
                <span className="rounded bg-emerald-500/15 border border-emerald-500/30 px-1.5 py-0.2 text-[10px] text-emerald-300">
                  免 TTS 撞音
                </span>
              ) : null}
              {shot.ttsFilename ? (
                <button
                  type="button"
                  onClick={tts.toggle}
                  className="inline-flex items-center gap-1 rounded-md border border-cyan-500/40 bg-cyan-500/15 hover:bg-cyan-500/30 px-2 py-0.5 text-[11px] font-medium text-cyan-200 cursor-pointer"
                >
                  {tts.playing ? <Square className="w-2.5 h-2.5 fill-current" /> : <Play className="w-2.5 h-2.5 fill-current" />}
                  <span>试听 {shot.ttsDuration ? `${shot.ttsDuration}s` : ''}</span>
                </button>
              ) : null}
              <button
                type="button"
                onClick={onGenerateTts}
                disabled={!shot.narration?.trim() || ttsBusy}
                className="inline-flex items-center gap-1 rounded-md border border-slate-700/80 bg-[#0c121e] hover:bg-slate-800 disabled:opacity-35 disabled:cursor-not-allowed px-2 py-0.5 text-[11px] font-medium text-slate-200 cursor-pointer"
              >
                {ttsBusy ? <Loader2 className="w-3 h-3 animate-spin text-cyan-400" /> : <Mic className="w-3 h-3 text-cyan-400" />}
                <span>{shot.ttsFilename ? '重配音' : '生成配音'}</span>
              </button>
              {shot.sfxMix ? (
                <span
                  title={`音效点：${(shot.sfxMix.timestampsMs || []).join(' / ')}ms`}
                  className="rounded bg-amber-500/10 border border-amber-500/30 px-1.5 py-0.2 text-[10px] text-amber-200"
                >
                  🔔 {shot.sfxMix.sfxName}
                </span>
              ) : null}
            </div>
          }
        />

        {shot.error || shot.videoError ? (
          <div className="rounded-lg border border-rose-500/30 bg-rose-500/10 px-2.5 py-1.5 text-xs text-rose-300">
            {shot.videoError || shot.error}
          </div>
        ) : null}

        <div className="mt-auto pt-0.5 flex items-center justify-between gap-2.5 flex-wrap">
          <div className="flex items-center gap-2.5 flex-wrap">
            <div className="flex items-center gap-1.5">
              <span className="text-[11px] text-slate-400 font-medium">运镜</span>
              <SelectDropdown
                size="sm"
                className="w-[150px]"
                value={shot.motion}
                onChange={onChangeMotion}
                options={MOTION_OPTIONS}
                renderIcon={(opt) => {
                  const IconComp = MOTION_ICONS[opt.icon];
                  return IconComp ? <IconComp className="w-3.5 h-3.5 text-cyan-400 shrink-0" /> : null;
                }}
              />
            </div>
            {showingVideo ? (
              <span className="inline-flex items-center gap-1 rounded-md border border-indigo-500/30 bg-indigo-500/10 px-2 py-1 text-[11px] font-medium text-indigo-200">
                <Film className="w-3 h-3 text-indigo-400" />
                <span>AI 原生动态{shot.videoDuration ? ` · ${shot.videoDuration}s` : ''}</span>
              </span>
            ) : null}
            <div className="flex items-center gap-1.5">
              <span className="text-[11px] text-slate-400 font-medium">时长</span>
              <SegmentedControl
                size="xs"
                variant="subtle"
                value={shot.duration}
                onChange={onChangeDuration}
                options={DURATION_OPTIONS}
              />
            </div>
          </div>

          <ShotGenerateButtons
            mode={mode}
            media={media}
            refCount={refCount}
            h3Ref2vReady={h3Ref2vReady}
            videoWorkflowLoaded={videoWorkflowLoaded}
            cloudVideoConfigured={cloudVideoConfigured}
            cloudKeepAudio={cloudKeepAudio}
            onReroll={onReroll}
            onGenerateRefVideo={onGenerateRefVideo}
            onGenerateVideo={onGenerateVideo}
            onGenerateCloudVideo={onGenerateCloudVideo}
          />
        </div>
        {footer}
      </div>
    </article>
  );
}
