// 成片合成与进度轮询


export function useCompose(ctx) {
  const {
    aspect,
    autoAlignTts,
    bgmFilename,
    bgmVolume,
    burnSubtitles,
    composeTimerRef,
    fetchLists,
    keepVideoAudio,
    projectId,
    pushToast,
    saveProjectNow,
    setComposeState,
    setComposing,
    shots,
    transitionType,
  } = ctx;

  const pollComposeJob = (cid) => {
    setComposing(true);
    setComposeState((prev) => ({ ...prev, visible: true, stage: prev.stage || '合成处理中…' }));
    clearInterval(composeTimerRef.current);
    const pollCompose = async () => {
      try {
        const cr = await fetch(`/api/compose/${cid}`);
        const cj = await cr.json();
        if (cj.status === 'done') {
          clearInterval(composeTimerRef.current);
          setComposing(false);
          setComposeState({
            visible: true,
            done: cj.total,
            total: cj.total,
            stage: `合成完成 · ${cj.width}×${cj.height} · ${cj.duration}s · 编码器 ${cj.encoder}`,
            videoUrl: cj.video_url,
            filename: cj.filename,
            cacheBust: Date.now(),
          });
          fetchLists();
          pushToast(`运镜成片合成完成 (${cj.duration}s)`, 'success');
        } else if (cj.status === 'failed' || cj.status === 'interrupted') {
          clearInterval(composeTimerRef.current);
          setComposing(false);
          setComposeState((prev) => ({
            ...prev,
            stage: `合成失败：${cj.error || '未知错误'}`,
          }));
          pushToast(`合成失败：${cj.error || '未知错误'}`, 'error');
        } else {
          setComposeState((prev) => ({
            ...prev,
            done: cj.done || 0,
            total: cj.total || prev.total,
            stage: cj.stage || '合成处理中…',
          }));
        }
      } catch (err) {
        clearInterval(composeTimerRef.current);
        setComposing(false);
        setComposeState((prev) => ({ ...prev, stage: `查询进度失败：${err.message}` }));
      }
    };

    composeTimerRef.current = setInterval(pollCompose, 1200);
    pollCompose();
  };

  const handleCompose = async () => {
    const readyShots = shots.filter((s) => Boolean(s.filename || s.videoFilename));
    if (!readyShots.length) return;
    const saved = await saveProjectNow();
    const pid = saved?.id || projectId || '';

    setComposing(true);
    setComposeState({
      visible: true,
      done: 0,
      total: readyShots.length + 1,
      stage: '正在提交 FFmpeg 运镜合成队列…',
      videoUrl: '',
      filename: '',
      cacheBust: Date.now(),
    });

    try {
      const r = await fetch('/api/compose', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          project_id: pid,
          shots: readyShots.map((s) => ({
            filename: s.filename || '',
            video_filename: s.videoFilename || '',
            use_video: Boolean(s.videoFilename && (s.useVideo !== false || !s.filename)),
            use_video_audio: keepVideoAudio,
            motion: s.motion,
            duration: s.duration,
            narration: s.narration || '',
            tts_filename: s.ttsFilename || '',
          })),
          width: aspect.width,
          height: aspect.height,
          fps: 30,
          transition: transitionType === 'none' ? 0 : transitionType === 'fastfade' ? 0.18 : 0.5,
          transition_type: transitionType,
          burn_subtitles: burnSubtitles,
          auto_align_tts: autoAlignTts,
          bgm_filename: bgmFilename,
          bgm_volume: bgmVolume,
        }),
      });
      const data = await r.json();
      if (!r.ok) throw new Error(data.error || `HTTP ${r.status}`);

      pollComposeJob(data.compose_id);
    } catch (e) {
      setComposing(false);
      setComposeState((prev) => ({ ...prev, stage: `提交失败：${e.message}` }));
      pushToast(`提交合成失败：${e.message}`, 'error');
    }
  };

  return {
    pollComposeJob,
    handleCompose,
  };
}
