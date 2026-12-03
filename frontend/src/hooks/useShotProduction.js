// 批量 / 单镜生图与生视频、上传分镜图
import { ACTIVE_BATCH_KEY } from '../data/presets';
import { isH3NativeSpeech, needsTts } from '../data/tts';
import { randomSeed } from '../lib/appRoute';

export function useShotProduction(ctx) {
  const {
    applyCompiledShots,
    aspect,
    autoRandomize,
    cloudKeepAudio,
    cloudVideoModel,
    dialogueMode,
    effectiveDialogueMode,
    ensureCompiledForImages,
    handleGenerateTts,
    health,
    imageEngine,
    mode,
    negativePrompt,
    prefix,
    projectId,
    pushToast,
    refImages,
    refreshHealth,
    resumeBatchPolling,
    saveProjectNow,
    scheduleSave,
    seed,
    setBatchRunning,
    setGpuProgress,
    setSeed,
    setShots,
    stateRef,
    videoProvider,
  } = ctx;

  const handleUploadShotImage = async (uid, file) => {
    try {
      const buf = await file.arrayBuffer();
      const r = await fetch('/api/upload-image', {
        method: 'POST',
        headers: {
          'Content-Type': 'application/octet-stream',
          'X-Filename': encodeURIComponent(file.name),
        },
        body: buf,
      });
      const data = await r.json();
      if (!r.ok) throw new Error(data.error || `HTTP ${r.status}`);
      setShots((prev) =>
        prev.map((s) =>
          s.uid === uid
            ? {
                ...s,
                filename: data.filename,
                seed: null,
                imgVer: (s.imgVer || 0) + 1,
                status: 'ready',
                error: '',
              }
            : s
        )
      );
      setTimeout(() => saveProjectNow(), 50);
      pushToast('已替换为本地图片', 'success');
    } catch (e) {
      pushToast(`图片上传失败：${e.message}`, 'error');
    }
  };

  const handleRunBatch = async ({ onlyMissing = false, overrideShots = null } = {}) => {
    let curShots = overrideShots || stateRef.current.shots || [];
    const preActive = curShots.filter(
      (s) =>
        (s.prompt.trim().length > 0 || (s.promptDirty && (s.sceneZh || '').trim())) &&
        (!onlyMissing || !s.filename)
    );
    if (preActive.some((s) => s.promptDirty)) {
      const compiled = await ensureCompiledForImages(preActive);
      if (!compiled) return;
      curShots = compiled;
    }
    const preUids = preActive.map((s) => s.uid);
    const activeShots = curShots.filter((s) => preUids.includes(s.uid) && s.prompt.trim().length > 0);
    if (!activeShots.length) {
      pushToast(onlyMissing ? '所有分镜图均已就绪' : '请至少填写一个分镜提示词', 'info');
      return;
    }

    let nextSeed = seed;
    if (autoRandomize) {
      nextSeed = randomSeed();
      setSeed(nextSeed);
    }
    const nextState = { ...stateRef.current, shots: curShots, seed: nextSeed };
    stateRef.current = nextState;
    const saved = await saveProjectNow(nextState);
    const pid = saved?.id || projectId || '';
    const submittedUids = activeShots.map((s) => s.uid);

    setBatchRunning(true);
    setShots((prev) =>
      prev.map((s) =>
        submittedUids.includes(s.uid) ? { ...s, status: 'queued', error: '' } : s
      )
    );
    setGpuProgress({ text: '正在提交批量队列…', done: 0, total: activeShots.length, busy: true });

    try {
      const useKontext =
        imageEngine === 'kontext' && refImages.length > 0 && Boolean(health?.kontext_ready);
      const r = await fetch('/api/generate', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          project_id: pid,
          prompts: activeShots.map((s) => s.prompt.trim()),
          shot_uids: submittedUids,
          prefix: prefix.trim(),
          negative_prompt: negativePrompt,
          seed: nextSeed,
          width: aspect.width,
          height: aspect.height,
          engine: useKontext ? 'kontext' : 'sdxl',
          ref_images: useKontext ? refImages : [],
        }),
      });
      const data = await r.json();
      if (!r.ok) throw new Error(data.error || `HTTP ${r.status}`);

      localStorage.setItem(
        ACTIVE_BATCH_KEY,
        JSON.stringify({ job_id: data.job_id, project_id: pid, submittedUids, jobType: 'image' })
      );
      resumeBatchPolling(data.job_id, submittedUids, 'image');
    } catch (e) {
      setBatchRunning(false);
      setShots((prev) =>
        prev.map((s) =>
          submittedUids.includes(s.uid) ? { ...s, status: 'error', error: e.message } : s
        )
      );
      setGpuProgress({ text: '提交失败', done: 0, total: 1, busy: false });
      pushToast(`提交失败：${e.message}`, 'error');
    }
  };

  const handleRunVideoBatch = async ({ onlyMissing = false, overrideShots = null } = {}) => {
    const curShots = overrideShots || stateRef.current.shots || [];
    const activeShots = curShots.filter(
      (s) =>
        (s.prompt.trim().length > 0 ||
          (s.videoPrompt || '').trim().length > 0 ||
          (s.dialogue || '').trim().length > 0 ||
          (s.promptDirty && (s.sceneZh || '').trim().length > 0) ||
          Boolean(s.filename)) &&
        (!onlyMissing || !s.videoFilename)
    );
    if (!activeShots.length) {
      pushToast(onlyMissing ? '所有分镜视频均已就绪' : '请至少填写一个分镜提示词', 'info');
      return;
    }

    let nextSeed = seed;
    if (autoRandomize) {
      nextSeed = randomSeed();
      setSeed(nextSeed);
    }
    const nextState = { ...stateRef.current, shots: curShots, seed: nextSeed };
    stateRef.current = nextState;
    const saved = await saveProjectNow(nextState);
    const pid = saved?.id || projectId || '';
    const submittedUids = activeShots.map((s) => s.uid);

    setBatchRunning(true);
    setShots((prev) =>
      prev.map((s) =>
        submittedUids.includes(s.uid) ? { ...s, videoStatus: 'queued', videoError: '' } : s
      )
    );
    setGpuProgress({ text: '正在提交 H3 视频队列…', done: 0, total: activeShots.length, busy: true });

    try {
      const activeProvider =
        videoProvider === 'bailian' && health?.cloud_video_configured
          ? 'bailian'
          : videoProvider === 'local_r2v' && health?.h3_ref2v_ready && refImages.length > 0
          ? 'local_r2v'
          : 'local';
      const fallbackLang = dialogueMode === 'dialogue_zh' ? 'zh' : 'en';
      const r = await fetch('/api/generate-video', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          project_id: pid,
          prefix: prefix.trim(),
          seed: nextSeed,
          width: aspect.width,
          height: aspect.height,
          provider: activeProvider,
          cloud_model: cloudVideoModel,
          keep_audio: activeProvider === 'bailian' ? cloudKeepAudio : true,
          ref_images: refImages,
          dialogue_mode: effectiveDialogueMode(activeShots),
          shots: activeShots.map((s) => ({
            uid: s.uid,
            prompt: s.prompt.trim(),
            video_prompt: (s.videoPrompt || '').trim(),
            dialogue: (s.dialogue || '').trim(),
            dialogue_lang: s.dialogueLang || fallbackLang,
            motion: s.motion || '',
            duration: Math.max(3, Math.min(10, Number(s.duration) || 5)),
            first_frame_filename: activeProvider === 'local_r2v' ? '' : s.filename || '',
            prompt_dirty: Boolean(s.promptDirty),
            scene_zh: s.sceneZh || '',
            narration: s.narration || '',
          })),
        }),
      });
      const data = await r.json();
      if (!r.ok) throw new Error(data.error || `HTTP ${r.status}`);
      if (data.compiled_shots?.length) applyCompiledShots(data.compiled_shots);

      localStorage.setItem(
        ACTIVE_BATCH_KEY,
        JSON.stringify({ job_id: data.job_id, project_id: pid, submittedUids, jobType: 'video' })
      );
      resumeBatchPolling(data.job_id, submittedUids, 'video');
    } catch (e) {
      setBatchRunning(false);
      setShots((prev) =>
        prev.map((s) =>
          submittedUids.includes(s.uid) ? { ...s, videoStatus: 'error', videoError: e.message } : s
        )
      );
      setGpuProgress({ text: '视频提交失败', done: 0, total: 1, busy: false });
      pushToast(`提交视频失败：${e.message}`, 'error');
    }
  };

  const handleProduceAll = async ({ onlyMissingImages = true } = {}) => {
    let latestShots = stateRef.current.shots || [];
    const h3NativeSpeech = isH3NativeSpeech(mode, videoProvider);
    const missingTts = latestShots.filter((s) => needsTts(s, h3NativeSpeech) && !s.ttsFilename);
    if (missingTts.length > 0) {
      if (!health?.tts_configured) {
        pushToast('未配置 TTS Key，已跳过自动配音并继续生成画面', 'info');
      } else {
        const ttsRes = await handleGenerateTts({ onlyMissing: true, silentNoCandidate: true });
        latestShots = ttsRes.shots || latestShots;
        if (!ttsRes.ok) {
          pushToast('配音合成失败，将继续提交画面任务（稍后可单独补配）', 'info');
        }
      }
    }

    if (mode === 'video') {
      const needVideos = latestShots.some(
        (s) =>
          (s.prompt.trim().length > 0 ||
            (s.videoPrompt || '').trim().length > 0 ||
            (s.dialogue || '').trim().length > 0 ||
            (s.promptDirty && (s.sceneZh || '').trim().length > 0) ||
            Boolean(s.filename)) &&
          (!onlyMissingImages || !s.videoFilename)
      );
      if (needVideos) {
        await handleRunVideoBatch({ onlyMissing: onlyMissingImages, overrideShots: latestShots });
      }
      return;
    }

    const needImages = latestShots.some(
      (s) =>
        (s.prompt.trim().length > 0 || (s.promptDirty && (s.sceneZh || '').trim().length > 0)) &&
        (!onlyMissingImages || !s.filename)
    );
    if (needImages) {
      await handleRunBatch({ onlyMissing: onlyMissingImages, overrideShots: latestShots });
    }
  };

  const handleRerollShot = async (uid) => {
    let target = (stateRef.current.shots || []).find((s) => s.uid === uid);
    if (!target) return;
    if (target.promptDirty) {
      const compiled = await ensureCompiledForImages([target]);
      if (!compiled) return;
      target = compiled.find((s) => s.uid === uid) || target;
    }
    const prompt = target.prompt.trim();
    if (!prompt) {
      setShots((prev) =>
        prev.map((s) => (s.uid === uid ? { ...s, status: 'error', error: '请先填写这一镜的场景描述' } : s))
      );
      return;
    }

    let pid = projectId;
    if (!pid) {
      const saved = await saveProjectNow();
      pid = saved?.id || '';
    }
    const nextSeed = (typeof target.seed === 'number' ? target.seed : seed) + 1;

    setShots((prev) =>
      prev.map((s) => (s.uid === uid ? { ...s, status: 'queued', error: '' } : s))
    );

    try {
      const useKontext =
        imageEngine === 'kontext' && refImages.length > 0 && Boolean(health?.kontext_ready);
      const r = await fetch('/api/generate', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          project_id: pid || '',
          prompts: [prompt],
          shot_uids: [uid],
          prefix: prefix.trim(),
          negative_prompt: negativePrompt,
          seed: nextSeed,
          width: aspect.width,
          height: aspect.height,
          engine: useKontext ? 'kontext' : 'sdxl',
          ref_images: useKontext ? refImages : [],
        }),
      });
      const data = await r.json();
      if (!r.ok) throw new Error(data.error || `HTTP ${r.status}`);

      const timer = setInterval(async () => {
        try {
          const sr = await fetch(`/api/status/${data.job_id}`);
          const sj = await sr.json();
          if (sj.status === 'done' && sj.items?.length) {
            clearInterval(timer);
            setShots((prev) =>
              prev.map((s) =>
                s.uid === uid
                  ? {
                      ...s,
                      filename: sj.items[0].filename,
                      seed: sj.items[0].seed,
                      imgVer: (s.imgVer || 0) + 1,
                      status: 'ready',
                      error: '',
                    }
                  : s
              )
            );
            setTimeout(() => saveProjectNow(), 50);
            refreshHealth();
            pushToast('单镜重绘完成', 'success');
          } else if (sj.status === 'failed' || sj.status === 'interrupted') {
            clearInterval(timer);
            setShots((prev) =>
              prev.map((s) =>
                s.uid === uid ? { ...s, status: 'error', error: sj.error || '重绘失败' } : s
              )
            );
            setTimeout(() => saveProjectNow(), 50);
            refreshHealth();
          } else {
            const nextStatus = sj.status === 'queued' ? 'queued' : 'running';
            setShots((prev) =>
              prev.map((s) => (s.uid === uid && s.status !== nextStatus ? { ...s, status: nextStatus } : s))
            );
          }
        } catch (err) {
          clearInterval(timer);
          setShots((prev) =>
            prev.map((s) => (s.uid === uid ? { ...s, status: 'error', error: err.message } : s))
          );
        }
      }, 1800);
    } catch (e) {
      setShots((prev) =>
        prev.map((s) => (s.uid === uid ? { ...s, status: 'error', error: e.message } : s))
      );
      pushToast(`重绘提交失败：${e.message}`, 'error');
    }
  };

  const handleGenerateVideoSingle = async (uid, useFirstFrame = false, providerOverride = null) => {
    const target = (stateRef.current.shots || []).find((s) => s.uid === uid);
    if (!target) return;
    const prompt = (target.prompt || '').trim();
    const videoPrompt = (target.videoPrompt || '').trim();
    const dialogue = (target.dialogue || '').trim();
    const ff = useFirstFrame && target.filename ? target.filename : '';
    const zhDraft = Boolean(target.promptDirty && (target.sceneZh || '').trim());
    if (!prompt && !videoPrompt && !dialogue && !ff && !zhDraft) {
      setShots((prev) =>
        prev.map((s) =>
          s.uid === uid ? { ...s, videoStatus: 'error', videoError: '请先填写这一镜的场景或动作描述' } : s
        )
      );
      return;
    }

    let pid = projectId;
    if (!pid) {
      const saved = await saveProjectNow();
      pid = saved?.id || '';
    }
    const nextSeed =
      (typeof target.videoSeed === 'number'
        ? target.videoSeed
        : typeof target.seed === 'number'
        ? target.seed
        : seed) + 1;

    const activeProvider =
      providerOverride ||
      (videoProvider === 'bailian' && health?.cloud_video_configured
        ? 'bailian'
        : videoProvider === 'local_r2v' && health?.h3_ref2v_ready && refImages.length > 0
        ? 'local_r2v'
        : 'local');
    const effFirstFrame = activeProvider === 'local_r2v' ? '' : ff;
    const fallbackLang = dialogueMode === 'dialogue_zh' ? 'zh' : 'en';

    setShots((prev) =>
      prev.map((s) =>
        s.uid === uid ? { ...s, videoStatus: 'queued', videoProvider: activeProvider, videoError: '' } : s
      )
    );

    try {
      const r = await fetch('/api/generate-video', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          project_id: pid || '',
          prefix: prefix.trim(),
          seed: nextSeed,
          width: aspect.width,
          height: aspect.height,
          provider: activeProvider,
          cloud_model: cloudVideoModel,
          keep_audio: activeProvider === 'bailian' ? cloudKeepAudio : true,
          ref_images: refImages,
          shots: [
            {
              uid,
              prompt,
              video_prompt: videoPrompt,
              dialogue,
              dialogue_lang: target.dialogueLang || fallbackLang,
              motion: target.motion || '',
              duration: Math.max(3, Math.min(10, Number(target.duration) || 5)),
              first_frame_filename: effFirstFrame,
              prompt_dirty: Boolean(target.promptDirty),
              scene_zh: target.sceneZh || '',
              narration: target.narration || '',
            },
          ],
          dialogue_mode: effectiveDialogueMode([target]),
        }),
      });
      const data = await r.json();
      if (!r.ok) throw new Error(data.error || `HTTP ${r.status}`);
      if (data.compiled_shots?.length) applyCompiledShots(data.compiled_shots);

      const timer = setInterval(async () => {
        try {
          const sr = await fetch(`/api/status/${data.job_id}`);
          const sj = await sr.json();
          if (sj.status === 'done' && sj.items?.length) {
            clearInterval(timer);
            const item = sj.items[0];
            setShots((prev) =>
              prev.map((s) =>
                s.uid === uid
                  ? {
                      ...s,
                      videoFilename: item.filename,
                      videoDuration: item.duration || s.duration || 5,
                      videoHasAudio: Boolean(item.has_audio),
                      videoSeed: item.seed ?? nextSeed,
                      videoMode: item.mode || (ff ? 'i2v' : 't2v'),
                      videoProgress: null,
                      videoVer: (s.videoVer || 0) + 1,
                      useVideo: true,
                      videoStatus: 'ready',
                      videoError: '',
                      sfxMix: null,
                    }
                  : s
              )
            );
            setTimeout(() => saveProjectNow(), 50);
            refreshHealth();
            pushToast(
              activeProvider === 'bailian'
                ? effFirstFrame
                  ? '云端图生视频完成 (万相)'
                  : '云端视频生成完成 (万相)'
                : activeProvider === 'local_r2v'
                ? '角色参考直出视频完成 (MiniMax H3 Ref2VA)'
                : effFirstFrame
                ? '图生视频完成 (MiniMax H3)'
                : '动态视频生成完成 (MiniMax H3)',
              'success'
            );
          } else if (sj.status === 'failed' || sj.status === 'interrupted') {
            clearInterval(timer);
            setShots((prev) =>
              prev.map((s) =>
                s.uid === uid ? { ...s, videoStatus: 'error', videoError: sj.error || '视频生成失败' } : s
              )
            );
            setTimeout(() => saveProjectNow(), 50);
            refreshHealth();
          } else {
            const prog = sj.progress?.shots?.[0] || null;
            const waiting = sj.status === 'queued' || prog?.stage === 'queued' || prog?.stage === 'pending';
            const nextStatus = waiting ? 'queued' : 'running';
            setShots((prev) =>
              prev.map((s) => (s.uid === uid ? { ...s, videoStatus: nextStatus, videoProgress: prog } : s))
            );
            if (prog) {
              setGpuProgress({
                text: `H3 生成 · ${prog.label}`,
                done: 0,
                total: 1,
                pct: sj.progress.pct,
                busy: true,
              });
            }
          }
        } catch (err) {
          clearInterval(timer);
          setShots((prev) =>
            prev.map((s) =>
              s.uid === uid ? { ...s, videoStatus: 'error', videoError: err.message } : s
            )
          );
        }
      }, 2800);
    } catch (e) {
      setShots((prev) =>
        prev.map((s) => (s.uid === uid ? { ...s, videoStatus: 'error', videoError: e.message } : s))
      );
      pushToast(`提交视频失败：${e.message}`, 'error');
    }
  };

  const toggleShotUseVideo = (uid, val) => {
    setShots((prev) => prev.map((s) => (s.uid === uid ? { ...s, useVideo: Boolean(val) } : s)));
    scheduleSave();
  };

  return {
    handleUploadShotImage,
    handleRunBatch,
    handleRunVideoBatch,
    handleProduceAll,
    handleRerollShot,
    handleGenerateVideoSingle,
    toggleShotUseVideo,
  };
}
