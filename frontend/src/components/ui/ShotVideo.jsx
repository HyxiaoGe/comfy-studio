import { useEffect, useRef } from 'react';

// 分镜预览播放器：
// - 不循环：播完停在末帧，再点播放从头开始
// - 退出全屏即暂停（原生全屏 / Safari 的 webkitendfullscreen 均处理）
// - 同一时刻只播一个分镜，开始播放时自动暂停其它分镜，避免声音叠在一起
const SELECTOR = 'video[data-shot-video]';

export default function ShotVideo({ src, className = '' }) {
  const ref = useRef(null);

  useEffect(() => {
    const el = ref.current;
    if (!el) return undefined;

    let wasFullscreen = false;
    const fsElement = () => document.fullscreenElement || document.webkitFullscreenElement || null;

    const onFsChange = () => {
      const isFs = fsElement() === el;
      if (wasFullscreen && !isFs) el.pause();
      wasFullscreen = isFs;
    };
    const onIosEndFs = () => el.pause();
    const onPlay = () => {
      document.querySelectorAll(SELECTOR).forEach((v) => {
        if (v !== el && !v.paused) v.pause();
      });
    };

    document.addEventListener('fullscreenchange', onFsChange);
    document.addEventListener('webkitfullscreenchange', onFsChange);
    el.addEventListener('webkitendfullscreen', onIosEndFs);
    el.addEventListener('play', onPlay);
    return () => {
      document.removeEventListener('fullscreenchange', onFsChange);
      document.removeEventListener('webkitfullscreenchange', onFsChange);
      el.removeEventListener('webkitendfullscreen', onIosEndFs);
      el.removeEventListener('play', onPlay);
    };
  }, []);

  return (
    <video
      ref={ref}
      data-shot-video=""
      src={src}
      controls
      playsInline
      preload="metadata"
      className={className}
    />
  );
}
