// 详情视图左侧的媒体区：AI 视频 / 静态分镜图 / 空状态，以及切换、上传、下载与生成中遮罩
import { Download, Film, Image as ImageIcon, Maximize2, Upload } from 'lucide-react';
import ShotVideo from '../ui/ShotVideo';
import BusyOverlay, { LIST_BUSY_LABELS } from './BusyOverlay';
import { shotNo } from './useShotMedia';

const VIDEO_MODE_LABEL = { r2v: '参考直出', i2v: '图生视频' };

export default function ShotMediaPreview({ shot, index, aspect, mode, imageEngine, media, onPickImage, onPreview, onToggleUseVideo }) {
  const { vidBusy, isBusy, hasImage, hasVideo, showingVideo, imgSrc, videoSrc } = media;
  return (
    <div
      className="relative rounded-xl border border-slate-800 bg-[#090d14] overflow-hidden flex items-center justify-center"
      style={{ aspectRatio: `${aspect.width} / ${aspect.height}` }}
    >
      {showingVideo ? (
        <>
          <ShotVideo key={videoSrc} src={videoSrc} className="w-full h-full object-cover bg-black" />
          <div className="absolute top-2 left-2 flex items-center gap-1 pointer-events-none">
            <span className="rounded-md bg-indigo-950/85 border border-indigo-400/40 px-1.5 py-0.5 text-[10px] font-semibold text-indigo-200">
              {VIDEO_MODE_LABEL[shot.videoMode] || 'AI 视频'}
            </span>
            {shot.videoHasAudio ? (
              <span className="rounded-md bg-cyan-950/85 border border-cyan-500/35 px-1.5 py-0.5 text-[10px] text-cyan-200">
                原生音
              </span>
            ) : null}
          </div>
          {hasImage ? (
            <button
              type="button"
              onClick={() => onToggleUseVideo?.(false)}
              title="切回预览并使用静态分镜图"
              className="absolute top-2 right-2 rounded-md bg-slate-950/85 border border-white/15 hover:border-blue-400/60 px-2 py-0.5 text-[10px] font-medium text-slate-200 cursor-pointer"
            >
              切到静图
            </button>
          ) : null}
        </>
      ) : shot.filename ? (
        <>
          <img
            src={imgSrc}
            alt={`分镜 #${index + 1}`}
            onClick={() => onPreview(imgSrc)}
            className="w-full h-full object-cover cursor-zoom-in transition-transform duration-300 group-hover:scale-[1.015]"
          />
          <div className="opacity-0 group-hover:opacity-100 absolute top-2 right-2 flex items-center gap-1 transition-opacity">
            {hasVideo ? (
              <button
                type="button"
                onClick={() => onToggleUseVideo?.(true)}
                title="切换到已生成的 AI 视频"
                className="rounded-lg bg-indigo-950/90 border border-indigo-400/40 px-2 py-1 text-[10px] font-medium text-indigo-200 hover:bg-indigo-900 cursor-pointer"
              >
                切到视频
              </button>
            ) : null}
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
          <div className="opacity-0 group-hover:opacity-100 transition-opacity absolute inset-x-2 bottom-2 flex items-center justify-between gap-2 pointer-events-none">
            <span className="pointer-events-auto rounded-md bg-slate-950/80 backdrop-blur-sm border border-white/10 px-2 py-0.5 text-[11px] tabular-nums text-slate-200">
              {shot.seed != null ? `seed ${shot.seed}` : '本地图'}
            </span>
            <a
              href={`/results/${encodeURIComponent(shot.filename)}`}
              download={shot.filename}
              title="下载原图"
              className="pointer-events-auto inline-flex items-center gap-1 rounded-md bg-slate-950/80 backdrop-blur-sm border border-blue-500/35 hover:bg-blue-600 px-2 py-0.5 text-[11px] text-blue-300 hover:text-white transition-colors"
            >
              <Download className="w-3 h-3" />
              <span>下载</span>
            </a>
          </div>
        </>
      ) : (
        <div className="flex flex-col items-center gap-2 text-slate-500 px-4 text-center">
          {mode === 'video' ? <Film className="w-6 h-6 opacity-50" /> : <ImageIcon className="w-6 h-6 opacity-50" />}
          <span className="text-xs">
            分镜 #{shotNo(index)} {mode === 'video' ? '待生成视频' : '待生成'}
          </span>
          <button
            type="button"
            onClick={onPickImage}
            className="inline-flex items-center gap-1 rounded-md border border-slate-700/80 bg-[#111827] hover:bg-slate-800 px-2 py-1 text-[11px] text-slate-300 cursor-pointer"
          >
            <Upload className="w-3 h-3" />
            <span>上传参考图</span>
          </button>
        </div>
      )}

      {isBusy ? <BusyOverlay shot={shot} vidBusy={vidBusy} imageEngine={imageEngine} labels={LIST_BUSY_LABELS} /> : null}
    </div>
  );
}
