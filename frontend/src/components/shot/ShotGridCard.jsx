// 故事板（网格）视图的分镜卡：媒体预览 + 一行摘要 + 重绘 / 拍视频
import { Film, Image as ImageIcon, Maximize2, Play, RefreshCw, Square, Upload, Video } from 'lucide-react';
import { MOTION_OPTIONS } from '../../data/presets';
import ShotVideo from '../ui/ShotVideo';
import BusyOverlay, { GRID_BUSY_LABELS } from './BusyOverlay';
import { shotNo } from './useShotMedia';

export default function ShotGridCard({
  shot,
  index,
  aspect,
  mode,
  imageEngine,
  videoWorkflowLoaded,
  media,
  tts,
  fileInputEl,
  onPickImage,
  onPreview,
  onReroll,
  onGenerateVideo,
  onToggleUseVideo,
}) {
  const { imgBusy, vidBusy, isBusy, hasImage, hasVideo, showingVideo, statusInfo, imgSrc, videoSrc } = media;
  const motionOpt = MOTION_OPTIONS.find((m) => m.value === shot.motion);
  return (
    <article className="group rounded-2xl border border-slate-800/90 hover:border-slate-700 bg-[#111827]/90 overflow-hidden flex flex-col transition-colors shadow-md shadow-black/25">
      {fileInputEl}
      <div
        className="relative bg-[#090d14] overflow-hidden flex items-center justify-center border-b border-slate-800"
        style={{ aspectRatio: `${aspect.width} / ${aspect.height}` }}
      >
        {showingVideo ? (
          <ShotVideo key={videoSrc} src={videoSrc} className="w-full h-full object-cover bg-black" />
        ) : shot.filename ? (
          <>
            <img
              src={imgSrc}
              alt={`分镜 #${index + 1}`}
              onClick={() => onPreview(imgSrc)}
              className="w-full h-full object-cover cursor-zoom-in transition-transform duration-300 group-hover:scale-[1.02]"
            />
            <div className="opacity-0 group-hover:opacity-100 absolute top-2 right-2 flex items-center gap-1 transition-opacity">
              <button
                type="button"
                onClick={onPickImage}
                title="上传本地图替换"
                className="rounded-lg bg-slate-950/80 border border-white/10 p-1.5 text-slate-200 hover:bg-slate-900 cursor-pointer"
              >
                <Upload className="w-3.5 h-3.5" />
              </button>
              <button
                type="button"
                onClick={() => onPreview(imgSrc)}
                title="查看大图"
                className="rounded-lg bg-slate-950/80 border border-white/10 p-1.5 text-slate-200 hover:bg-slate-900 cursor-pointer"
              >
                <Maximize2 className="w-3.5 h-3.5" />
              </button>
            </div>
          </>
        ) : (
          <div className="flex flex-col items-center gap-1.5 text-slate-500">
            {mode === 'video' ? <Film className="w-6 h-6 opacity-50" /> : <ImageIcon className="w-6 h-6 opacity-50" />}
            <span className="text-xs">
              #{shotNo(index)} {mode === 'video' ? '待生成视频' : '待生成'}
            </span>
          </div>
        )}

        <div className="absolute top-2 left-2 flex items-center gap-1.5 pointer-events-none">
          <span className="rounded-md bg-slate-950/80 backdrop-blur-sm border border-white/10 px-2 py-0.5 text-[11px] font-mono font-bold text-blue-300">
            #{shotNo(index)}
          </span>
          <span className={`rounded-full border px-2 py-0.5 text-[10px] font-medium backdrop-blur-sm ${statusInfo.cls}`}>
            {statusInfo.label}
          </span>
          {showingVideo && shot.videoHasAudio ? (
            <span className="rounded-full border border-cyan-500/35 bg-cyan-950/80 px-1.5 py-0.5 text-[10px] text-cyan-200 backdrop-blur-sm">
              原生音
            </span>
          ) : null}
        </div>

        {hasImage && hasVideo ? (
          <button
            type="button"
            onClick={() => onToggleUseVideo?.(!showingVideo)}
            title={showingVideo ? '切换显示/使用静态分镜图' : '切换使用 AI 动态视频'}
            className="absolute bottom-2 right-2 rounded-md bg-slate-950/85 border border-white/15 hover:border-indigo-400/60 px-2 py-0.5 text-[10px] font-medium text-slate-200 cursor-pointer"
          >
            {showingVideo ? '切回静态图' : '切回 AI 视频'}
          </button>
        ) : null}

        {isBusy ? <BusyOverlay shot={shot} vidBusy={vidBusy} imageEngine={imageEngine} labels={GRID_BUSY_LABELS} /> : null}
      </div>

      <div className="p-3 flex-1 flex flex-col gap-2.5">
        <div className="text-[13px] text-slate-100 leading-snug min-h-[2.4em]">
          {shot.narration?.trim() ? (
            <p className="line-clamp-2">{shot.narration}</p>
          ) : (
            <p className="text-slate-500 text-xs line-clamp-2">{shot.sceneZh || shot.prompt || '暂无描述'}</p>
          )}
        </div>

        <div className="mt-auto pt-2 border-t border-slate-800/80 flex items-center justify-between gap-2 text-[11px] text-slate-400">
          <div className="flex items-center gap-2">
            <span>{motionOpt?.label || '运镜'}</span>
            <span>·</span>
            <span className="tabular-nums">{shot.duration}s</span>
            {shot.ttsFilename ? (
              <button
                type="button"
                onClick={tts.toggle}
                className="inline-flex items-center gap-1 rounded bg-cyan-500/15 border border-cyan-500/30 px-1.5 py-0.5 text-cyan-200 cursor-pointer"
              >
                {tts.playing ? <Square className="w-2.5 h-2.5 fill-current" /> : <Play className="w-2.5 h-2.5 fill-current" />}
                <span>{shot.ttsDuration}s</span>
              </button>
            ) : null}
          </div>

          <div className="flex items-center gap-1.5">
            {mode !== 'video' ? (
              <button
                type="button"
                onClick={onReroll}
                disabled={isBusy}
                title="重新绘制静态分镜图"
                className="inline-flex items-center gap-1 rounded-md border border-slate-700/80 bg-[#0c121e] hover:bg-slate-800 disabled:opacity-40 px-2 py-1 text-[11px] font-medium text-slate-200 cursor-pointer"
              >
                <RefreshCw className={`w-3 h-3 text-blue-400 ${imgBusy ? 'animate-spin' : ''}`} />
                <span>重绘</span>
              </button>
            ) : null}
            {videoWorkflowLoaded ? (
              <button
                type="button"
                onClick={() => onGenerateVideo?.(hasImage)}
                disabled={isBusy}
                title={hasImage ? '以当前图片为首帧生成 MiniMax H3 动态视频' : '用 MiniMax H3 生成动态视频'}
                className="inline-flex items-center gap-1 rounded-md border border-indigo-500/40 bg-indigo-500/15 hover:bg-indigo-500/30 disabled:opacity-40 px-2 py-1 text-[11px] font-medium text-indigo-200 cursor-pointer"
              >
                <Video className={`w-3 h-3 ${vidBusy ? 'animate-pulse' : ''}`} />
                <span>{hasVideo ? '重拍视频' : mode === 'video' ? '拍视频' : '转视频'}</span>
              </button>
            ) : null}
          </div>
        </div>
      </div>
    </article>
  );
}
