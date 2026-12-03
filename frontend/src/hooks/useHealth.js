// 服务端 / 显卡状态轮询，以及依赖它的默认引擎切换
import { useCallback, useEffect } from 'react';
import { HEALTH_CACHE_KEY } from '../lib/appRoute';

export function useHealth(ctx) {
  const {
    batchRunning,
    health,
    imageEngine,
    manualEngineRef,
    manualTransitionRef,
    manualVideoProvRef,
    mode,
    refImages,
    setGpuProgress,
    setHealth,
    setImageEngine,
    setTransitionType,
    setVideoProvider,
    shots,
    transitionType,
    videoProvider,
  } = ctx;

  const refreshHealth = useCallback(async () => {
    try {
      const r = await fetch('/api/health');
      const h = await r.json();
      setHealth(h);
      try {
        localStorage.setItem(HEALTH_CACHE_KEY, JSON.stringify(h));
      } catch {
        // ignore quota errors
      }
      if (!batchRunning) {
        if (h.active_job) {
          const pg = h.active_job.progress;
          setGpuProgress({
            text: `后台队列：${h.active_job.done}/${h.active_job.total}${pg?.label ? ` · ${pg.label}` : ''}`,
            done: h.active_job.done,
            total: h.active_job.total,
            pct: pg ? pg.pct : undefined,
            busy: true,
          });
        } else {
          setGpuProgress({
            text: h.queued ? `排队中 (${h.queued})` : '显卡队列：空闲',
            done: 0,
            total: 1,
            busy: false,
          });
        }
      }
    } catch {
      setHealth(null);
    }
  }, [batchRunning, setGpuProgress, setHealth]);

  useEffect(() => {
    if (
      !manualEngineRef.current &&
      refImages.length > 0 &&
      health?.kontext_ready &&
      imageEngine !== 'kontext'
    ) {
      setImageEngine('kontext');
    } else if (refImages.length === 0 && imageEngine === 'kontext') {
      setImageEngine('sdxl');
    }
  }, [health?.kontext_ready, refImages, imageEngine, manualEngineRef, setImageEngine]);

  useEffect(() => {
    if (
      !manualVideoProvRef.current &&
      mode === 'video' &&
      refImages.length > 0 &&
      health?.h3_ref2v_ready &&
      videoProvider === 'local'
    ) {
      setVideoProvider('local_r2v');
    } else if (
      videoProvider === 'local_r2v' &&
      (refImages.length === 0 || (health && !health.h3_ref2v_ready))
    ) {
      setVideoProvider('local');
    }
  }, [health, manualVideoProvRef, mode, refImages.length, setVideoProvider, videoProvider]);

  useEffect(() => {
    const anyVid = shots.some((s) => Boolean(s.videoFilename && (s.useVideo !== false || !s.filename)));
    if (!manualTransitionRef.current && anyVid && transitionType === 'fade') {
      setTransitionType('fastfade');
    }
  }, [manualTransitionRef, setTransitionType, shots, transitionType]);

  return {
    refreshHealth,
  };
}
