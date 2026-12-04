// 导演助手与画布的联动（单镜返工、改戏后刷新、接管渲染任务）
import { useCallback } from 'react';
import QuickReworkBar from '../components/QuickReworkBar';
import { ACTIVE_BATCH_KEY } from '../data/presets';

export function useAgentBridge(ctx) {
  const {
    activeStep,
    fetchAssets,
    openProjectById,
    projectId,
    resumeBatchPolling,
    saveProjectNow,
    setAgentOpen,
    setAgentRequest,
    setShots,
    stateRef,
  } = ctx;

  // ==================== 导演 Agent 联动 ====================
  const sendAgentFromShot = (text, shotIndex0, autoRender) => {
    setAgentOpen(true);
    setAgentRequest({
      id: Date.now(),
      text,
      focusShotIndex: shotIndex0 + 1,
      autoRenderSingle: Boolean(autoRender),
    });
  };

  const handleAgentProjectUpdated = useCallback(async () => {
    const pid = stateRef.current.projectId;
    if (!pid) return;
    // 先提交本地还没保存的改动：只发差异，不会覆盖 Agent 在服务端改过的字段；然后拉取最新项目
    await saveProjectNow();
    await openProjectById(pid, activeStep, { updateHistory: false, skipComposeRestore: true, silent: true });
    fetchAssets();
  }, [activeStep, fetchAssets, openProjectById, saveProjectNow, stateRef]);

  const handleAgentJobStarted = useCallback(
    (jobId, uids) => {
      if (!jobId || !uids?.length) return;
      setShots((prev) =>
        prev.map((x) => (uids.includes(x.uid) ? { ...x, videoStatus: 'queued', videoError: '' } : x))
      );
      localStorage.setItem(
        ACTIVE_BATCH_KEY,
        JSON.stringify({ job_id: jobId, project_id: stateRef.current.projectId, submittedUids: uids, jobType: 'video' })
      );
      resumeBatchPolling(jobId, uids, 'video');
    },
    [resumeBatchPolling, setShots, stateRef]
  );

  const renderShotFooter = (shot, idx) => (
    <QuickReworkBar key={`rw_${shot.uid}`} shotIndex={idx} onSend={sendAgentFromShot} disabled={!projectId} />
  );

  return {
    sendAgentFromShot,
    handleAgentProjectUpdated,
    handleAgentJobStarted,
    renderShotFooter,
  };
}
