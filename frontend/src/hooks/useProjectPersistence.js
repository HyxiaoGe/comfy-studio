// 项目保存（只提交差异）、加载、历史列表与资产列表刷新
import { useCallback, useEffect, useRef } from 'react';
import { ASPECT_RATIOS, MOTION_CYCLE } from '../data/presets';
import { diffPayload, toPayload } from '../data/projectSync';

export function useProjectPersistence(ctx) {
  const {
    initializedRef,
    manualDialogueRef,
    manualEngineRef,
    manualTransitionRef,
    manualVideoProvRef,
    saveTimerRef,
    setActors,
    setAspectValue,
    setAudioFiles,
    setComposeState,
    setDialogueMode,
    setHistoryComps,
    setHistoryProjects,
    setMode,
    setNegativePrompt,
    setPrefix,
    setProjectId,
    setRefImages,
    setSaveState,
    setSeed,
    setSfxList,
    setShots,
    setTitle,
    setTransitionType,
    stateRef,
    uidRef,
  } = ctx;

  // 服务端最后确认过的项目（toPayload 形状）。保存时只提交相对它的改动，
  // 不会把后台任务 / 导演 Agent 刚写入、而本地还没拿到的字段用旧值覆盖回去。
  const syncedRef = useRef(null);

  const saveProjectNow = useCallback(async (overrideState = null) => {
    clearTimeout(saveTimerRef.current);
    setSaveState('saving');
    const cur = overrideState || stateRef.current;
    const payload = toPayload(cur);
    const base = syncedRef.current;
    try {
      let project;
      if (payload.id && base && base.id === payload.id) {
        const body = diffPayload(base, payload);
        if (!body) {
          setSaveState('saved');
          return { id: payload.id };
        }
        const r = await fetch(`/api/projects/${encodeURIComponent(payload.id)}`, {
          method: 'PATCH',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(body),
        });
        const data = await r.json();
        project = r.ok ? data.project : null;
      } else {
        // 新建项目（或还没有基准时）：整份提交
        const r = await fetch('/api/projects', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(payload),
        });
        const data = await r.json();
        project = r.ok ? data.project : null;
      }
      if (project) {
        // 基准取「本次提交的内容」而不是服务端返回值：服务端返回里可能带着本地还没有的新结果，
        // 拿它当基准会让下一次差异把本地旧值当成改动提交上去
        syncedRef.current = { ...payload, id: project.id };
        setProjectId(project.id);
        stateRef.current.projectId = project.id;
        setSaveState('saved');
        return project;
      }
      setSaveState('error');
    } catch {
      setSaveState('error');
    }
    return null;
  }, [saveTimerRef, setProjectId, setSaveState, stateRef]);

  const scheduleSave = useCallback(() => {
    if (!initializedRef.current) return;
    setSaveState('saving');
    clearTimeout(saveTimerRef.current);
    saveTimerRef.current = setTimeout(() => {
      saveProjectNow();
    }, 500);
  }, [initializedRef, saveProjectNow, saveTimerRef, setSaveState]);

  const fetchLists = useCallback(async () => {
    try {
      const [pr, cr, ar] = await Promise.all([
        fetch('/api/projects'),
        fetch('/api/compositions'),
        fetch('/api/audio'),
      ]);
      const [pd, cd, ad] = await Promise.all([pr.json(), cr.json(), ar.json()]);
      if (pr.ok) setHistoryProjects(pd.projects || []);
      if (cr.ok) setHistoryComps(cd.compositions || []);
      if (ar.ok) setAudioFiles(ad.files || []);
    } catch {
      // ignore
    }
  }, [setAudioFiles, setHistoryComps, setHistoryProjects]);

  const fetchAssets = useCallback(async () => {
    try {
      const [ar, sr] = await Promise.all([fetch('/api/actors'), fetch('/api/sfx')]);
      const [ad, sd] = await Promise.all([ar.json(), sr.json()]);
      if (ar.ok) setActors(ad.actors || []);
      if (sr.ok) setSfxList(sd.sfx || []);
    } catch {
      // ignore
    }
  }, [setActors, setSfxList]);

  useEffect(() => {
    fetchAssets();
  }, [fetchAssets]);

  const restoreCompositionForProject = useCallback(async (pid) => {
    try {
      const r = await fetch('/api/compositions');
      const data = await r.json();
      const list = data.compositions || [];
      setHistoryComps(list);
      const match = list.find((c) => c.status === 'done' && c.file_exists && c.project_id === pid);
      if (match) {
        setComposeState({
          visible: true,
          done: 1,
          total: 1,
          stage: `成片就绪 · ${match.width}×${match.height} · ${match.duration}s · 编码器 ${match.encoder || 'h264'}`,
          videoUrl: match.video_url,
          filename: match.filename,
          cacheBust: Date.now(),
        });
      } else {
        setComposeState((prev) => ({ ...prev, visible: false, videoUrl: '' }));
      }
    } catch {
      // ignore
    }
  }, [setComposeState, setHistoryComps]);

  const applyProjectRecord = useCallback((proj) => {
    if (!proj) return;
    setProjectId(proj.id);
    setTitle(proj.title || '未命名分镜项目');
    setPrefix(proj.prefix || '');
    setNegativePrompt(proj.negative_prompt || '');
    setSeed(typeof proj.seed === 'number' ? proj.seed : 42);
    const av = `${proj.width || 1344}x${proj.height || 768}`;
    if (ASPECT_RATIOS.some((a) => a.value === av)) {
      setAspectValue(av);
    }
    manualEngineRef.current = false;
    manualVideoProvRef.current = false;
    manualTransitionRef.current = false;
    manualDialogueRef.current = false;
    const loadedRefs = Array.isArray(proj.ref_images) ? proj.ref_images : [];
    setRefImages(loadedRefs);
    const hydrated = (proj.shots || []).map((s, idx) => {
      const m = /^shot_(\d+)$/.exec(s.uid || '');
      if (m) uidRef.current = Math.max(uidRef.current, Number(m[1]) + 1);
      return {
        uid: s.uid || `shot_${uidRef.current++}`,
        prompt: s.prompt || '',
        videoPrompt: s.videoPrompt || '',
        dialogue: s.dialogue || '',
        dialogueLang: s.dialogueLang || s.dialogue_lang || '',
        narration: s.narration || '',
        ttsFilename: s.ttsFilename || '',
        ttsDuration: Number(s.ttsDuration) || 0,
        motion: s.motion || MOTION_CYCLE[idx % MOTION_CYCLE.length],
        duration: Number(s.duration) || 4,
        filename: s.filename || '',
        imgVer: Number(s.imgVer) || (s.filename ? 1 : 0),
        seed: typeof s.seed === 'number' ? s.seed : null,
        status: s.filename ? 'ready' : s.status === 'error' ? 'error' : 'idle',
        error: s.error || '',
        videoFilename: s.videoFilename || '',
        videoVer: Number(s.videoVer) || (s.videoFilename ? 1 : 0),
        videoDuration: Number(s.videoDuration) || 0,
        videoHasAudio: Boolean(s.videoHasAudio),
        videoSeed: typeof s.videoSeed === 'number' ? s.videoSeed : null,
        videoMode: s.videoMode || '',
        useVideo: Boolean(s.videoFilename && (s.useVideo !== false || !s.filename)),
        videoStatus: s.videoFilename ? 'ready' : s.videoStatus === 'error' ? 'error' : 'idle',
        videoError: s.videoError || '',
        sceneZh: typeof s.sceneZh === 'string' ? s.sceneZh : typeof s.scene_zh === 'string' ? s.scene_zh : '',
        promptDirty: Boolean(s.promptDirty),
        sfxMix: s.sfxMix && typeof s.sfxMix === 'object' ? s.sfxMix : null,
      };
    });
    setShots(hydrated);
    // 保存基准：用补完默认值之后的数据生成，避免首次保存把这些默认值误判为改动
    syncedRef.current = toPayload({
      projectId: proj.id,
      title: proj.title,
      mode: proj.mode,
      dialogueMode: proj.dialogue_mode,
      prefix: proj.prefix,
      negativePrompt: proj.negative_prompt,
      seed: typeof proj.seed === 'number' ? proj.seed : 42,
      aspectValue: `${proj.width || 1344}x${proj.height || 768}`,
      refImages: loadedRefs,
      shots: hydrated,
    });
    const inferredDm =
      proj.dialogue_mode && proj.dialogue_mode !== 'narration'
        ? proj.dialogue_mode
        : hydrated.some((s) => (s.dialogue || '').trim() && s.dialogueLang === 'zh')
        ? 'dialogue_zh'
        : hydrated.some((s) => Boolean((s.dialogue || '').trim())) ||
          loadedRefs.some((r) => Boolean(r.audioFilename))
        ? 'dialogue_en'
        : 'narration';
    setDialogueMode(inferredDm);
    const hasVidClips = hydrated.some((s) => Boolean(s.videoFilename));
    setTransitionType(hasVidClips || proj.mode === 'video' ? 'fastfade' : 'fade');
    setMode(proj.mode === 'video' ? 'video' : 'storyboard');
    setSaveState('saved');
  }, [manualDialogueRef, manualEngineRef, manualTransitionRef, manualVideoProvRef, setAspectValue, setDialogueMode, setMode, setNegativePrompt, setPrefix, setProjectId, setRefImages, setSaveState, setSeed, setShots, setTitle, setTransitionType, uidRef]);

  return {
    syncedRef,
    saveProjectNow,
    scheduleSave,
    fetchLists,
    fetchAssets,
    restoreCompositionForProject,
    applyProjectRecord,
  };
}
