// 首页 / 项目 / 步骤之间的跳转、新建空白项目、播放历史成片
import { useCallback, useEffect } from 'react';
import { DEFAULT_NEGATIVE_PROMPT, HOME_STYLE_OPTIONS, STYLE_CHIPS } from '../data/presets';
import { buildStudioPath, parseAppRoute, pushBrowserPath } from '../lib/appRoute';

export function useNavigation(ctx) {
  const {
    applyProjectRecord,
    aspectValue,
    buildShot,
    fetchLists,
    homeCreationMode,
    manualDialogueRef,
    pushToast,
    restoreCompositionForProject,
    saveProjectNow,
    seed,
    setActiveStep,
    setActiveView,
    setComposeState,
    setDialogueMode,
    setDrawerOpen,
    setMode,
    setNegativePrompt,
    setPrefix,
    setProjectId,
    setRefImages,
    setShots,
    setTitle,
    stateRef,
  } = ctx;

  const openProjectById = useCallback(
    async (pid, preferredStep = null, { updateHistory = true, skipComposeRestore = false, silent = false } = {}) => {
      const r = await fetch(`/api/projects/${encodeURIComponent(pid)}`);
      const data = await r.json();
      if (!r.ok || !data.project) return false;
      applyProjectRecord(data.project);
      if (!skipComposeRestore) {
        await restoreCompositionForProject(data.project.id);
      }
      const projShots = data.project.shots || [];
      const hasAnyContent = projShots.some(
        (s) => (s.prompt || '').trim() || (s.narration || '').trim() || (s.sceneZh || '').trim()
      );
      const hasAnyReady = projShots.some((s) => Boolean(s.filename || s.videoFilename));
      const targetStep = preferredStep || (hasAnyReady || hasAnyContent ? 2 : 1);
      setActiveView('studio');
      setActiveStep(targetStep);
      setDrawerOpen(false);
      if (updateHistory) {
        pushBrowserPath(buildStudioPath(data.project.id, targetStep));
      }
      if (!silent) pushToast(`已打开项目：${data.project.title}`, 'info');
      return true;
    },
    [applyProjectRecord, pushToast, restoreCompositionForProject, setActiveStep, setActiveView, setDrawerOpen]
  );

  const navigateHome = useCallback((updateHistory = true) => {
    setActiveView('home');
    if (updateHistory) pushBrowserPath('/');
  }, [setActiveView]);

  const navigateStep = useCallback(
    async (step) => {
      const safeStep = [1, 2, 3].includes(Number(step)) ? Number(step) : 1;
      let pid = stateRef.current.projectId;
      if (!pid) {
        const saved = await saveProjectNow();
        pid = saved?.id || stateRef.current.projectId;
      }
      setActiveView('studio');
      setActiveStep(safeStep);
      if (pid) pushBrowserPath(buildStudioPath(pid, safeStep));
    },
    [saveProjectNow, setActiveStep, setActiveView, stateRef]
  );

  useEffect(() => {
    const onPopState = async () => {
      const route = parseAppRoute(window.location.pathname);
      if (route.view === 'home') {
        setActiveView('home');
        return;
      }
      if (route.projectId) {
        const targetStep = route.step || 1;
        if (route.projectId === stateRef.current.projectId) {
          setActiveView('studio');
          setActiveStep(targetStep);
        } else {
          const ok = await openProjectById(route.projectId, targetStep, { updateHistory: false });
          if (!ok) {
            setActiveView('home');
            pushBrowserPath('/', true);
          }
        }
      }
    };
    window.addEventListener('popstate', onPopState);
    return () => window.removeEventListener('popstate', onPopState);
  }, [openProjectById, setActiveStep, setActiveView, stateRef]);

  const createBlankProject = useCallback(async () => {
    const isVid = homeCreationMode === 'video';
    const blankShots = [buildShot('', 0), buildShot('', 1)].map((s) => ({
      ...s,
      duration: isVid ? 5 : 4,
    }));
    const nextState = {
      projectId: '',
      title: isVid ? '新建音画短片' : '新建分镜项目',
      mode: homeCreationMode,
      dialogueMode: 'narration',
      prefix: isVid ? HOME_STYLE_OPTIONS[0].prefix : STYLE_CHIPS[0].prefix,
      negativePrompt: DEFAULT_NEGATIVE_PROMPT,
      seed,
      aspectValue,
      shots: blankShots,
      refImages: [],
    };
    setMode(homeCreationMode);
    setDialogueMode('narration');
    manualDialogueRef.current = false;
    setRefImages([]);
    setProjectId(null);
    setTitle(nextState.title);
    setPrefix(nextState.prefix);
    setNegativePrompt(nextState.negativePrompt);
    setShots(blankShots);
    setComposeState((prev) => ({ ...prev, visible: false, videoUrl: '' }));
    const saved = await saveProjectNow(nextState);
    const nextPid = saved?.id || stateRef.current.projectId;
    fetchLists();
    setActiveView('studio');
    setActiveStep(1);
    if (nextPid) pushBrowserPath(buildStudioPath(nextPid, 1));
    setDrawerOpen(false);
    pushToast(isVid ? '已创建空白音画短片项目' : '已创建空白分镜项目', 'success');
  }, [aspectValue, buildShot, fetchLists, homeCreationMode, manualDialogueRef, pushToast, saveProjectNow, seed, setActiveStep, setActiveView, setComposeState, setDialogueMode, setDrawerOpen, setMode, setNegativePrompt, setPrefix, setProjectId, setRefImages, setShots, setTitle, stateRef]);

  const handlePlayComposition = useCallback(
    async (c) => {
      const ts = Date.now();
      setComposeState({
        visible: true,
        done: 1,
        total: 1,
        stage: `成片就绪 · ${c.width}×${c.height} · ${c.duration}s · 编码器 ${c.encoder || 'h264'}`,
        videoUrl: c.video_url,
        filename: c.filename,
        cacheBust: ts,
        autoPlay: true,
      });
      setActiveView('studio');
      setActiveStep(3);
      setDrawerOpen(false);
      if (typeof window !== 'undefined') {
        window.scrollTo({ top: 0, behavior: 'smooth' });
      }
      if (c.project_id) {
        const opened = await openProjectById(c.project_id, 3, {
          updateHistory: true,
          skipComposeRestore: true,
        });
        if (!opened && stateRef.current.projectId) {
          pushBrowserPath(buildStudioPath(stateRef.current.projectId, 3));
        }
      } else if (stateRef.current.projectId) {
        pushBrowserPath(buildStudioPath(stateRef.current.projectId, 3));
      }
    },
    [openProjectById, setActiveStep, setActiveView, setComposeState, setDrawerOpen, stateRef]
  );

  return {
    openProjectById,
    navigateHome,
    navigateStep,
    createBlankProject,
    handlePlayComposition,
  };
}
