// 生图 / 生视频进行中时盖在媒体区上的遮罩（网格卡与详情卡共用，文案不同）
import { Loader2 } from 'lucide-react';

export const GRID_BUSY_LABELS = {
  videoQueued: '排队生成视频…',
  videoRunning: 'H3 视频渲染中…',
  imageQueued: '排队中…',
  imageRunning: '绘制中…',
};

export const LIST_BUSY_LABELS = {
  videoQueued: '排队等待中…',
  videoRunning: 'MiniMax H3 生成中…',
  imageQueued: '排队等待显存…',
  imageRunning: 'SDXL 绘制中…',
};

export default function BusyOverlay({ shot, vidBusy, imageEngine, labels }) {
  const text = vidBusy
    ? shot.videoStatus === 'queued'
      ? labels.videoQueued
      : shot.videoProvider === 'bailian'
      ? '万相云端生成中…'
      : shot.videoProgress?.label || labels.videoRunning
    : shot.status === 'queued'
    ? labels.imageQueued
    : imageEngine === 'kontext'
    ? 'Kontext 绘制中…'
    : labels.imageRunning;
  return (
    <div className="absolute inset-0 bg-[#090d14]/75 backdrop-blur-[2px] flex flex-col items-center justify-center gap-2 text-xs font-semibold text-slate-100">
      <Loader2 className="w-5 h-5 text-blue-400 animate-spin" />
      <span>{text}</span>
      {vidBusy && shot.videoProgress?.pct > 0 ? (
        <div className="w-2/3 h-1 rounded-full bg-slate-800 overflow-hidden">
          <div className="h-full bg-indigo-400 transition-all duration-500" style={{ width: `${shot.videoProgress.pct}%` }} />
        </div>
      ) : null}
    </div>
  );
}
