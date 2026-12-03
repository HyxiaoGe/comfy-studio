// 分镜卡的媒体派生状态：忙碌状态、当前展示视频还是静图、图片 / 视频地址（带字幕预览防抖）
import { useEffect, useState } from 'react';

export const STATUS_STYLE = {
  idle: { label: '待生成', cls: 'bg-slate-800/90 text-slate-400 border-slate-700' },
  queued: { label: '排队中', cls: 'bg-amber-500/15 text-amber-300 border-amber-500/30' },
  running: { label: '绘制中', cls: 'bg-blue-500/15 text-blue-300 border-blue-500/30' },
  ready: { label: '已出图', cls: 'bg-emerald-500/15 text-emerald-300 border-emerald-500/30' },
  error: { label: '失败', cls: 'bg-rose-500/15 text-rose-300 border-rose-500/30' },
};

const VIDEO_STATUS = { label: 'AI 视频', cls: 'bg-indigo-500/20 text-indigo-200 border-indigo-400/40' };

export function shotNo(index) {
  return String(index + 1).padStart(2, '0');
}

export function useShotMedia(shot) {
  const cleanNarr = (shot.narration || '').trim();
  // 字幕预览视频按旁白实时渲染：停止输入 420ms 后再换地址，避免每敲一个字都重新请求
  const [debouncedNarr, setDebouncedNarr] = useState(cleanNarr);
  useEffect(() => {
    if (!cleanNarr) {
      setDebouncedNarr('');
      return undefined;
    }
    const timer = setTimeout(() => setDebouncedNarr(cleanNarr), 420);
    return () => clearTimeout(timer);
  }, [cleanNarr]);

  const imgBusy = shot.status === 'queued' || shot.status === 'running';
  const vidBusy = shot.videoStatus === 'queued' || shot.videoStatus === 'running';
  const hasImage = Boolean(shot.filename);
  const hasVideo = Boolean(shot.videoFilename);
  const showingVideo = hasVideo && (shot.useVideo !== false || !hasImage);
  const imgSrc = shot.filename ? `/results/${encodeURIComponent(shot.filename)}?v=${shot.imgVer || 1}` : '';
  const videoSrc = shot.videoFilename
    ? debouncedNarr
      ? `/api/subtitled-video/${encodeURIComponent(shot.videoFilename)}?text=${encodeURIComponent(debouncedNarr)}&v=${shot.videoVer || 1}`
      : `/videos/${encodeURIComponent(shot.videoFilename)}?v=${shot.videoVer || 1}`
    : '';
  return {
    imgBusy,
    vidBusy,
    isBusy: imgBusy || vidBusy,
    hasImage,
    hasVideo,
    showingVideo,
    statusInfo: showingVideo ? VIDEO_STATUS : STATUS_STYLE[shot.status] || STATUS_STYLE.idle,
    imgSrc,
    videoSrc,
  };
}
