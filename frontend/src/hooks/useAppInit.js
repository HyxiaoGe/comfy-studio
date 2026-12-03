// 首次加载：按地址恢复项目、恢复未完成的批量任务
import { useEffect } from 'react';
import { ACTIVE_BATCH_KEY } from '../data/presets';
import { buildStudioPath, pushBrowserPath } from '../lib/appRoute';

export function useAppInit(ctx) {
  const {
    applyProjectRecord,
    batchTimerRef,
    bgmTimerRef,
    composeTimerRef,
    fetchLists,
    initRouteRef,
    initializedRef,
    pushToast,
    refreshHealth,
    restoreCompositionForProject,
    resumeBatchPolling,
    saveTimerRef,
    setActiveStep,
    setActiveView,
    stateRef,
  } = ctx;

  useEffect(() => {
    let cancelled = false;
    const initRoute = initRouteRef.current;

    (async () => {
      let restoredProj = null;
      if (initRoute.view === 'studio' && initRoute.projectId) {
        try {
          const r = await fetch(`/api/projects/${encodeURIComponent(initRoute.projectId)}`);
          const data = await r.json();
          if (!cancelled && r.ok && data.project) {
            restoredProj = data.project;
            applyProjectRecord(data.project);
            await restoreCompositionForProject(data.project.id);
            const projShots = data.project.shots || [];
            const hasContent = projShots.some(
              (s) => (s.prompt || '').trim() || (s.narration || '').trim() || (s.sceneZh || '').trim()
            );
            const hasReady = projShots.some((s) => Boolean(s.filename || s.videoFilename));
            const resolvedStep = initRoute.step || (hasReady || hasContent ? 2 : 1);
            setActiveView('studio');
            setActiveStep(resolvedStep);
            pushBrowserPath(buildStudioPath(data.project.id, resolvedStep), true);
          } else if (!cancelled) {
            setActiveView('home');
            pushBrowserPath('/', true);
            pushToast('未找到该项目，已返回首页', 'info');
          }
        } catch {
          if (!cancelled) {
            setActiveView('home');
            pushBrowserPath('/', true);
          }
        }
      } else {
        try {
          const r = await fetch('/api/projects/latest');
          const data = await r.json();
          if (!cancelled && r.ok && data.project) {
            restoredProj = data.project;
            applyProjectRecord(data.project);
            await restoreCompositionForProject(data.project.id);
          }
        } catch {
          // ignore
        }
      }

      if (!cancelled) {
        initializedRef.current = true;
        fetchLists();
        try {
          const raw = localStorage.getItem(ACTIVE_BATCH_KEY);
          if (raw) {
            const saved = JSON.parse(raw);
            const activePid = restoredProj?.id || stateRef.current.projectId;
            if (saved?.job_id && Array.isArray(saved.submittedUids) && saved.project_id === activePid) {
              setActiveView('studio');
              setActiveStep(2);
              pushBrowserPath(buildStudioPath(activePid, 2), true);
              resumeBatchPolling(saved.job_id, saved.submittedUids, saved.jobType || 'image');
            } else {
              localStorage.removeItem(ACTIVE_BATCH_KEY);
            }
          }
        } catch {
          localStorage.removeItem(ACTIVE_BATCH_KEY);
        }
      }
    })();

    return () => {
      cancelled = true;
      // 卸载时要清掉「当前」正在跑的定时器，所以这里有意读取 ref 的最新值
      /* eslint-disable react-hooks/exhaustive-deps */
      clearInterval(batchTimerRef.current);
      clearInterval(composeTimerRef.current);
      clearInterval(bgmTimerRef.current);
      clearTimeout(saveTimerRef.current);
      /* eslint-enable react-hooks/exhaustive-deps */
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    refreshHealth();
    const id = setInterval(refreshHealth, 8000);
    return () => clearInterval(id);
  }, [refreshHealth]);

  return {

  };
}
