// 生图 / 生视频批量任务的进度轮询与结果回填
import { useCallback } from 'react';
import { ACTIVE_BATCH_KEY } from '../data/presets';

export function useJobPolling(ctx) {
  const {
    batchTimerRef,
    pushToast,
    refreshHealth,
    saveProjectNow,
    setBatchRunning,
    setGpuProgress,
    setShots,
    stateRef,
  } = ctx;

  const resumeBatchPolling = useCallback(
    (jobId, submittedUids, jobType = 'image') => {
      setBatchRunning(true);
      clearInterval(batchTimerRef.current);

      const pollOnce = async () => {
        try {
          const sr = await fetch(`/api/status/${jobId}`);
          const sj = await sr.json();
          if (!sr.ok) throw new Error(sj.error || `HTTP ${sr.status}`);

          const isVid = (sj.mode || jobType) === 'video';
          const applyJobToList = (list) => {
            let changed = false;
            const nextList = list.map((card) => {
              const idx = submittedUids.indexOf(card.uid);
              if (idx === -1) return card;
              // 新任务的结果带 index，单镜失败时不能再按数组位置对应；旧任务没有 index 时按位置兜底
              const items = sj.items || [];
              const item = items.some((it) => typeof it.index === 'number')
                ? items.find((it) => it.index === idx)
                : items[idx];
              const failure = (sj.failed || []).find((f) => f.index === idx);
              if (isVid) {
                const prog = sj.progress?.shots?.[idx] || null;
                if (item && card.videoFilename !== item.filename) {
                  changed = true;
                  return {
                    ...card,
                    videoProgress: null,
                    videoFilename: item.filename,
                    videoDuration: item.duration || card.duration || 5,
                    videoHasAudio: Boolean(item.has_audio),
                    videoSeed: item.seed ?? null,
                    videoMode: item.mode || 't2v',
                    videoVer: (card.videoVer || 0) + 1,
                    useVideo: true,
                    videoStatus: 'ready',
                    videoError: '',
                    sfxMix: null,
                  };
                }
                if (failure && !item) {
                  if (card.videoStatus === 'error' && card.videoError === failure.error) return card;
                  changed = true;
                  return { ...card, videoStatus: 'error', videoProgress: null, videoError: failure.error };
                }
                if (sj.status === 'running' && !item && prog) {
                  const waiting = prog.stage === 'queued' || prog.stage === 'pending';
                  return { ...card, videoStatus: waiting ? 'queued' : 'running', videoError: '', videoProgress: prog };
                }
                if (sj.status === 'running' && idx === Math.max(0, (sj.current_index || 1) - 1) && !item) {
                  return { ...card, videoStatus: 'running', videoError: '' };
                }
                if (sj.status === 'queued' && !item) {
                  return { ...card, videoStatus: 'queued', videoError: '', videoProgress: null };
                }
                if ((sj.status === 'failed' || sj.status === 'interrupted') && !item) {
                  changed = true;
                  return {
                    ...card,
                    videoStatus: 'error',
                    videoProgress: null,
                    videoError: sj.error || '视频生成中断或失败',
                  };
                }
                return card;
              }

              if (item && card.filename !== item.filename) {
                changed = true;
                return {
                  ...card,
                  filename: item.filename,
                  seed: item.seed,
                  imgVer: (card.imgVer || 0) + 1,
                  status: 'ready',
                  error: '',
                };
              }
              if (failure && !item) {
                if (card.status === 'error' && card.error === failure.error) return card;
                changed = true;
                return { ...card, status: 'error', error: failure.error };
              }
              if (sj.status === 'running' && idx === Math.max(0, (sj.current_index || 1) - 1) && !card.filename) {
                return { ...card, status: 'running', error: '' };
              }
              if (sj.status === 'queued' && !card.filename) {
                return { ...card, status: 'queued', error: '' };
              }
              if ((sj.status === 'failed' || sj.status === 'interrupted') && !card.filename) {
                changed = true;
                return { ...card, status: 'error', error: sj.error || '生成中断或失败' };
              }
              return card;
            });
            return { nextList, changed };
          };

          const { nextList: syncedShots, changed: syncChanged } = applyJobToList(
            stateRef.current.shots || []
          );
          let anyChanged = syncChanged;
          if (syncChanged) {
            stateRef.current = { ...stateRef.current, shots: syncedShots };
          }
          setShots((prev) => applyJobToList(prev).nextList);

          const unitLabel = isVid ? '段视频' : '镜';
          if (sj.status === 'running') {
            const stageLabel = sj.progress?.label ? ` · ${sj.progress.label}` : '';
            setGpuProgress({
              text: `${isVid ? 'H3 生成' : '生成'}第 ${Math.min(sj.done + 1, sj.total)}/${sj.total} ${unitLabel}${stageLabel}`,
              done: sj.done,
              total: sj.total,
              pct: sj.progress ? sj.progress.pct : undefined,
              busy: true,
            });
          } else if (sj.status === 'queued') {
            setGpuProgress({ text: `排队中（共 ${sj.total} ${unitLabel}）`, done: 0, total: sj.total, busy: true });
          } else if (sj.status === 'done') {
            clearInterval(batchTimerRef.current);
            setBatchRunning(false);
            localStorage.removeItem(ACTIVE_BATCH_KEY);
            const failedN = (sj.failed || []).length;
            const okN = sj.total - failedN;
            setGpuProgress({
              text: failedN ? `完成 ${okN}/${sj.total}，${failedN} 镜失败` : `全部完成 ${sj.done}/${sj.total}`,
              done: sj.done,
              total: sj.total,
              busy: false,
            });
            anyChanged = true;
            if (failedN) {
              pushToast(
                `${isVid ? 'AI 视频' : '分镜'}完成 ${okN}/${sj.total}，${failedN} 镜失败（失败原因见卡片），可点「一键补全缺${isVid ? '视频' : '图'}」重跑`,
                'error'
              );
            } else {
              pushToast(`${isVid ? 'AI 视频' : '分镜'}全部生成完成（${sj.done}/${sj.total}）`, 'success');
            }
            refreshHealth();
          } else if (sj.status === 'failed' || sj.status === 'interrupted') {
            clearInterval(batchTimerRef.current);
            setBatchRunning(false);
            localStorage.removeItem(ACTIVE_BATCH_KEY);
            setGpuProgress({ text: `任务未完成：${sj.error || '已中断'}`, done: sj.done, total: sj.total, busy: false });
            anyChanged = true;
            pushToast(sj.error || '批量生成中断', 'error');
            refreshHealth();
          }

          if (anyChanged) {
            await saveProjectNow({ ...stateRef.current, shots: syncedShots });
          }
        } catch {
          clearInterval(batchTimerRef.current);
          setBatchRunning(false);
          localStorage.removeItem(ACTIVE_BATCH_KEY);
          setGpuProgress({ text: '状态轮询异常', done: 0, total: 1, busy: false });
        }
      };

      batchTimerRef.current = setInterval(pollOnce, isVidInterval(jobType));
      pollOnce();
    },
    [batchTimerRef, pushToast, refreshHealth, saveProjectNow, setBatchRunning, setGpuProgress, setShots, stateRef]
  );

  function isVidInterval(jobType) {
    return jobType === 'video' ? 3000 : 1800;
  }

  return {
    resumeBatchPolling,
    isVidInterval,
  };
}
