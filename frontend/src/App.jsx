import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  ACTIVE_BATCH_KEY,
  ASPECT_RATIOS,
  CUSTOM_CHIPS_KEY,
  DEFAULT_NEGATIVE_PROMPT,
  HOME_STYLE_OPTIONS,
  MAX_SHOT_COUNT,
  MAX_TARGET_DURATION,
  MIN_SHOT_COUNT,
  MIN_TARGET_DURATION,
  MOTION_CYCLE,
  STYLE_CHIPS,
} from './data/presets';
import { useToast } from './components/ui/ToastProvider';
import { diffPayload, toPayload } from './data/projectSync';
import TopBar from './components/TopBar';
import StudioStepper from './components/StudioStepper';
import HomePage from './components/HomePage';
import { hasNativeVoice, isH3NativeSpeech, isVoiced, needsTts } from './data/tts';
import StepOneScript from './components/StepOneScript';
import StepTwoProduction from './components/StepTwoProduction';
import StepThreeCompose from './components/StepThreeCompose';
import HistoryDrawer from './components/HistoryDrawer';
import Lightbox from './components/Lightbox';
import AssetLibraryModal from './components/AssetLibraryModal';
import DirectorSidebar from './components/DirectorSidebar';
import QuickReworkBar from './components/QuickReworkBar';

const HEALTH_CACHE_KEY = 'comfy_studio_last_health_v1';

function randomSeed() {
  return Math.floor(Math.random() * 2147483647) + 1;
}

function parseAppRoute(pathname) {
  const clean = (pathname || '/').replace(/\/+$/, '') || '/';
  if (clean === '/') return { view: 'home', projectId: null, step: 1 };
  const m = /^\/projects\/([^/]+)(?:\/step\/([123]))?$/.exec(clean);
  if (m) {
    return {
      view: 'studio',
      projectId: decodeURIComponent(m[1]),
      step: m[2] ? Number(m[2]) : null,
    };
  }
  return { view: 'home', projectId: null, step: 1 };
}

function buildStudioPath(pid, step = 1) {
  const safeStep = [1, 2, 3].includes(Number(step)) ? Number(step) : 1;
  if (!pid) return '/';
  return `/projects/${encodeURIComponent(pid)}/step/${safeStep}`;
}

function pushBrowserPath(path, replace = false) {
  if (typeof window === 'undefined') return;
  if (window.location.pathname === path) return;
  if (replace) {
    window.history.replaceState(null, '', path);
  } else {
    window.history.pushState(null, '', path);
  }
}

function loadCustomChips() {
  try {
    const arr = JSON.parse(localStorage.getItem(CUSTOM_CHIPS_KEY) || '[]');
    return Array.isArray(arr) ? arr : [];
  } catch {
    return [];
  }
}

export default function App() {
  const { pushToast } = useToast();

  const uidRef = useRef(1);
  const nextUid = useCallback(() => `shot_${uidRef.current++}`, []);

  const initRouteRef = useRef(null);
  if (!initRouteRef.current) {
    initRouteRef.current = parseAppRoute(
      typeof window !== 'undefined' ? window.location.pathname : '/'
    );
  }

  const [activeView, setActiveView] = useState(initRouteRef.current.view); // home | studio
  const [activeStep, setActiveStep] = useState(initRouteRef.current.step || 1); // 1 | 2 | 3
  const [homeCreationMode, setHomeCreationMode] = useState('storyboard'); // storyboard | video
  const [mode, setMode] = useState('storyboard');
  const [projectId, setProjectId] = useState(null);
  const [title, setTitle] = useState('未命名分镜项目');
  const [storyIdea, setStoryIdea] = useState('');
  const [storyPlanMode, setStoryPlanMode] = useState('duration'); // duration | shots
  const [aiTargetDuration, setAiTargetDuration] = useState(30);
  const [aiShotCount, setAiShotCount] = useState(6);
  const [homeVisualStyle, setHomeVisualStyle] = useState('');
  const [generatingStoryboard, setGeneratingStoryboard] = useState(false);
  const [prefix, setPrefix] = useState('');
  const [negativePrompt, setNegativePrompt] = useState(DEFAULT_NEGATIVE_PROMPT);
  const [seed, setSeed] = useState(42);
  const [autoRandomize, setAutoRandomize] = useState(false);
  const [aspectValue, setAspectValue] = useState('1344x768');
  const [shots, setShots] = useState([]);
  const [customChips, setCustomChips] = useState(() => loadCustomChips());
  const [saveState, setSaveState] = useState('saved');

  // DeepSeek narration, dialogue mode, TTS & compose audio/subtitle options
  const [narrationStyle, setNarrationStyle] = useState('绘本故事');
  const [dialogueMode, setDialogueMode] = useState('narration'); // narration | dialogue_en | dialogue_zh
  const [bindingVoiceKey, setBindingVoiceKey] = useState('');
  const [generatingNarration, setGeneratingNarration] = useState(false);
  const [ttsVoice, setTtsVoice] = useState('Cherry');
  const [generatingTts, setGeneratingTts] = useState(false);
  const [ttsBusyUid, setTtsBusyUid] = useState('');
  const [transitionType, setTransitionType] = useState('fade');
  const [burnSubtitles, setBurnSubtitles] = useState(true);
  const [autoAlignTts, setAutoAlignTts] = useState(true);
  const [keepVideoAudio, setKeepVideoAudio] = useState(true);
  const [refImages, setRefImages] = useState([]);
  const [imageEngine, setImageEngine] = useState('sdxl'); // sdxl | kontext
  const [videoProvider, setVideoProvider] = useState('local'); // local | local_r2v | bailian
  const [cloudVideoModel, setCloudVideoModel] = useState('wan2.6-i2v-flash');
  const [cloudKeepAudio, setCloudKeepAudio] = useState(false);
  const [audioFiles, setAudioFiles] = useState([]);
  const [bgmFilename, setBgmFilename] = useState('');
  const [bgmVolume, setBgmVolume] = useState(0.32);
  const [bgmTags, setBgmTags] = useState(
    "Warm acoustic guitar, gentle felt piano, soft glockenspiel bells, cozy healing children's storybook instrumental, no vocals"
  );
  const [bgmBpm, setBgmBpm] = useState(92);
  const [bgmDuration, setBgmDuration] = useState(25);
  const [suggestingBgm, setSuggestingBgm] = useState(false);
  const [generatingBgm, setGeneratingBgm] = useState(false);

  const [health, setHealth] = useState(() => {
    try {
      const cached = JSON.parse(localStorage.getItem(HEALTH_CACHE_KEY) || 'null');
      return cached ? { ...cached, _stale: true } : null;
    } catch {
      return null;
    }
  });
  const [gpuProgress, setGpuProgress] = useState({ text: '显卡队列：空闲', done: 0, total: 1, busy: false });
  const [batchRunning, setBatchRunning] = useState(false);
  const [composing, setComposing] = useState(false);
  const [composeState, setComposeState] = useState({
    visible: false,
    done: 0,
    total: 1,
    stage: '',
    videoUrl: '',
    filename: '',
    cacheBust: 1,
  });

  const [drawerOpen, setDrawerOpen] = useState(false);
  const [viewMode, setViewMode] = useState('list'); // list | grid
  const [historyProjects, setHistoryProjects] = useState([]);
  const [historyComps, setHistoryComps] = useState([]);
  const [lightboxSrc, setLightboxSrc] = useState('');
  const [actors, setActors] = useState([]);
  const [sfxList, setSfxList] = useState([]);
  const [assetModalOpen, setAssetModalOpen] = useState(false);
  const [compilingUids, setCompilingUids] = useState([]);
  const [agentOpen, setAgentOpen] = useState(
    () => typeof window !== 'undefined' && window.innerWidth >= 1280
  );
  const [agentRequest, setAgentRequest] = useState(null);

  const batchTimerRef = useRef(null);
  const composeTimerRef = useRef(null);
  const bgmTimerRef = useRef(null);
  const saveTimerRef = useRef(null);
  const initializedRef = useRef(false);
  const manualEngineRef = useRef(false);
  const manualVideoProvRef = useRef(false);
  const manualTransitionRef = useRef(false);
  const manualDialogueRef = useRef(false);

  const stateRef = useRef({});
  stateRef.current = {
    projectId,
    title,
    mode,
    dialogueMode,
    prefix,
    negativePrompt,
    seed,
    aspectValue,
    shots,
    refImages,
  };

  const aspect = useMemo(
    () => ASPECT_RATIOS.find((a) => a.value === aspectValue) || ASPECT_RATIOS[0],
    [aspectValue]
  );

  const buildShot = useCallback(
    (prompt = '', idx = 0, narration = '') => ({
      uid: nextUid(),
      prompt,
      videoPrompt: '',
      dialogue: '',
      dialogueLang: '',
      narration,
      ttsFilename: '',
      ttsDuration: 0,
      motion: MOTION_CYCLE[idx % MOTION_CYCLE.length],
      duration: 4,
      filename: '',
      imgVer: 0,
      seed: null,
      status: 'idle',
      error: '',
      videoFilename: '',
      videoVer: 0,
      videoDuration: 0,
      videoHasAudio: false,
      videoSeed: null,
      videoMode: '',
      useVideo: false,
      videoStatus: 'idle',
      videoError: '',
      sceneZh: '',
      promptDirty: false,
      sfxMix: null,
    }),
    [nextUid]
  );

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
  }, []);

  const scheduleSave = useCallback(() => {
    if (!initializedRef.current) return;
    setSaveState('saving');
    clearTimeout(saveTimerRef.current);
    saveTimerRef.current = setTimeout(() => {
      saveProjectNow();
    }, 500);
  }, [saveProjectNow]);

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
  }, []);

  const fetchAssets = useCallback(async () => {
    try {
      const [ar, sr] = await Promise.all([fetch('/api/actors'), fetch('/api/sfx')]);
      const [ad, sd] = await Promise.all([ar.json(), sr.json()]);
      if (ar.ok) setActors(ad.actors || []);
      if (sr.ok) setSfxList(sd.sfx || []);
    } catch {
      // ignore
    }
  }, []);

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
  }, []);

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
  }, []);

  const handleGenerateStoryboard = useCallback(async ({ source = 'step1' } = {}) => {
    const cleanIdea = storyIdea.trim();
    if (!cleanIdea) {
      pushToast('请先输入故事创意或主题', 'error');
      return;
    }
    const rawDur = aiTargetDuration === '' ? MIN_TARGET_DURATION : Number(aiTargetDuration);
    const clampedDuration = Math.max(
      MIN_TARGET_DURATION,
      Math.min(MAX_TARGET_DURATION, Number.isFinite(rawDur) ? Math.round(rawDur) : MIN_TARGET_DURATION)
    );
    const rawShots = aiShotCount === '' ? MIN_SHOT_COUNT : Number(aiShotCount);
    const clampedShots = Math.max(
      MIN_SHOT_COUNT,
      Math.min(MAX_SHOT_COUNT, Number.isFinite(rawShots) ? Math.round(rawShots) : MIN_SHOT_COUNT)
    );
    setAiTargetDuration(clampedDuration);
    setAiShotCount(clampedShots);
    const targetMode = source === 'home' ? homeCreationMode : mode;
    const activeRefs = source === 'home' ? [] : stateRef.current.refImages || [];
    const activeStyle = source === 'home' ? homeVisualStyle : stateRef.current.prefix || '';
    const activeDm = source === 'home' ? 'narration' : dialogueMode || 'narration';
    setGeneratingStoryboard(true);
    try {
      const r = await fetch('/api/storyboard', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          idea: cleanIdea,
          shot_count: clampedShots,
          target_duration: storyPlanMode === 'duration' ? clampedDuration : 0,
          visual_style: activeStyle,
          narration_style: narrationStyle,
          mode: targetMode,
          ref_images: activeRefs,
          dialogue_mode: activeDm,
          project_id: source === 'home' ? '' : stateRef.current.projectId || '',
        }),
      });
      const data = await r.json();
      if (!r.ok) throw new Error(data.error || `HTTP ${r.status}`);
      const sb = data.storyboard || {};
      const nextShots = (sb.shots || []).map((s, idx) => ({
        ...buildShot(s.prompt || '', idx, s.narration || ''),
        sceneZh: s.scene_zh || s.sceneZh || '',
        videoPrompt: s.video_prompt || s.videoPrompt || '',
        dialogue: s.dialogue || '',
        dialogueLang:
          s.dialogue_lang ||
          s.dialogueLang ||
          (activeDm === 'dialogue_zh' ? 'zh' : activeDm === 'dialogue_en' ? 'en' : ''),
        motion: s.motion || MOTION_CYCLE[idx % MOTION_CYCLE.length],
        duration: Number(s.duration) || (targetMode === 'video' ? 5 : 4),
      }));
      if (!nextShots.length) {
        throw new Error('AI 未返回有效分镜，请调整创意后再试');
      }
      const nextRefs = activeRefs;
      const keepPid = source === 'home' ? '' : stateRef.current.projectId || '';
      const fallbackPrefix =
        targetMode === 'video' ? HOME_STYLE_OPTIONS[0].prefix : STYLE_CHIPS[0].prefix;
      const nextState = {
        projectId: keepPid,
        title: sb.title || cleanIdea.slice(0, 18),
        mode: targetMode,
        dialogueMode: activeDm,
        prefix: sb.prefix || stateRef.current.prefix || fallbackPrefix,
        negativePrompt: sb.negative_prompt || stateRef.current.negativePrompt || DEFAULT_NEGATIVE_PROMPT,
        seed: stateRef.current.seed || 42,
        aspectValue: stateRef.current.aspectValue || '1344x768',
        shots: nextShots,
        refImages: nextRefs,
      };
      setMode(targetMode);
      setDialogueMode(activeDm);
      setRefImages(nextRefs);
      if (!keepPid) setProjectId(null);
      setComposeState((prev) => ({ ...prev, visible: false, videoUrl: '' }));
      setTitle(nextState.title);
      setPrefix(nextState.prefix);
      setNegativePrompt(nextState.negativePrompt);
      setShots(nextShots);
      const saved = await saveProjectNow(nextState);
      const nextPid = saved?.id || stateRef.current.projectId;
      fetchLists();
      setActiveView('studio');
      setActiveStep(1);
      if (nextPid) pushBrowserPath(buildStudioPath(nextPid, 1));
      pushToast(
        `已用 ${data.model || 'DeepSeek'} 生成「${nextState.title}」(${nextShots.length} 镜)`,
        'success'
      );
    } catch (e) {
      pushToast(e.message, 'error');
    } finally {
      setGeneratingStoryboard(false);
    }
  }, [
    aiShotCount,
    aiTargetDuration,
    buildShot,
    dialogueMode,
    fetchLists,
    homeCreationMode,
    homeVisualStyle,
    mode,
    narrationStyle,
    pushToast,
    saveProjectNow,
    storyIdea,
    storyPlanMode,
  ]);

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
  }, [batchRunning]);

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
  }, [health?.kontext_ready, refImages, imageEngine]);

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
  }, [health, mode, refImages.length, videoProvider]);

  useEffect(() => {
    const anyVid = shots.some((s) => Boolean(s.videoFilename && (s.useVideo !== false || !s.filename)));
    if (!manualTransitionRef.current && anyVid && transitionType === 'fade') {
      setTransitionType('fastfade');
    }
  }, [shots, transitionType]);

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
    [pushToast, refreshHealth, saveProjectNow]
  );

  function isVidInterval(jobType) {
    return jobType === 'video' ? 3000 : 1800;
  }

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
      clearInterval(batchTimerRef.current);
      clearInterval(composeTimerRef.current);
      clearInterval(bgmTimerRef.current);
      clearTimeout(saveTimerRef.current);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    refreshHealth();
    const id = setInterval(refreshHealth, 8000);
    return () => clearInterval(id);
  }, [refreshHealth]);

  const handleGenerateNarration = async () => {
    if (!shots.length) return;
    setGeneratingNarration(true);
    try {
      const r = await fetch('/api/narration', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          title,
          prefix,
          style: narrationStyle,
          shots: shots.map((s) => ({ prompt: s.prompt, duration: s.duration })),
        }),
      });
      const data = await r.json();
      if (!r.ok) throw new Error(data.error || `HTTP ${r.status}`);
      const arr = data.narrations || [];
      setShots((prev) =>
        prev.map((s, idx) => ({
          ...s,
          narration: typeof arr[idx] === 'string' ? arr[idx] : s.narration,
          ttsFilename: typeof arr[idx] === 'string' ? '' : s.ttsFilename,
          ttsDuration: typeof arr[idx] === 'string' ? 0 : s.ttsDuration,
        }))
      );
      setTimeout(() => saveProjectNow(), 50);
      pushToast(`已用 ${data.model || 'DeepSeek'} 生成 ${arr.length} 条中文解说词`, 'success');
    } catch (e) {
      pushToast(e.message, 'error');
    } finally {
      setGeneratingNarration(false);
    }
  };

  const handleGenerateTts = async (arg = null) => {
    const opts =
      typeof arg === 'object' && arg !== null && !arg.nativeEvent
        ? arg
        : { targetUid: typeof arg === 'string' ? arg : null };
    const { targetUid = null, onlyMissing = false, silentNoCandidate = false } = opts;

    const curShots = stateRef.current.shots || [];
    const h3NativeSpeech = isH3NativeSpeech(mode, videoProvider);
    const candidates = curShots.filter((s) => {
      if (targetUid && s.uid !== targetUid) return false;
      if (!(s.narration || '').trim()) return false;
      // 当镜头含角色原声台词且使用本地 H3 音画直出时，默认跳过 TTS 旁白以免盖过角色原声，仅保留中文字幕烧录
      if (!targetUid && hasNativeVoice(s, h3NativeSpeech)) return false;
      if (onlyMissing && s.ttsFilename) return false;
      return true;
    });
    if (!candidates.length) {
      if (!silentNoCandidate) {
        pushToast(onlyMissing ? '所有旁白均已完成配音' : '请先填写或生成中文旁白文案', 'info');
      }
      return { ok: true, count: 0, shots: curShots };
    }
    if (targetUid) {
      setTtsBusyUid(targetUid);
    } else {
      setGeneratingTts(true);
    }
    try {
      const r = await fetch('/api/tts', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          voice: ttsVoice,
          items: candidates.map((s) => ({ uid: s.uid, text: s.narration.trim() })),
        }),
      });
      const data = await r.json();
      if (!r.ok) throw new Error(data.error || `HTTP ${r.status}`);
      const byUid = Object.fromEntries((data.results || []).map((x) => [x.uid, x]));
      const applyTtsResults = (list) =>
        list.map((s) => {
          const hit = byUid[s.uid];
          if (!hit) return s;
          return {
            ...s,
            ttsFilename: hit.filename,
            ttsDuration: hit.duration || 0,
          };
        });
      const mergedShots = applyTtsResults(stateRef.current.shots || []);
      stateRef.current = { ...stateRef.current, shots: mergedShots };
      setShots(applyTtsResults);
      await saveProjectNow({ ...stateRef.current, shots: mergedShots });
      pushToast(`已完成 ${data.results?.length || 0} 条语音合成 (${ttsVoice})`, 'success');
      return { ok: true, count: data.results?.length || 0, shots: mergedShots };
    } catch (e) {
      pushToast(e.message, 'error');
      return { ok: false, count: 0, shots: stateRef.current.shots || [], error: e.message };
    } finally {
      setGeneratingTts(false);
      setTtsBusyUid('');
    }
  };

  const handleUploadAudio = async (file) => {
    try {
      const buf = await file.arrayBuffer();
      const r = await fetch('/api/upload-audio', {
        method: 'POST',
        headers: {
          'Content-Type': 'application/octet-stream',
          'X-Filename': encodeURIComponent(file.name),
        },
        body: buf,
      });
      const data = await r.json();
      if (!r.ok) throw new Error(data.error || `HTTP ${r.status}`);
      await fetchLists();
      setBgmFilename(data.filename);
      pushToast(`已上传背景音乐：${data.filename}`, 'success');
    } catch (e) {
      pushToast(`上传失败：${e.message}`, 'error');
    }
  };

  const handleSuggestBgmTags = async () => {
    setSuggestingBgm(true);
    try {
      const r = await fetch('/api/bgm/suggest', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          title,
          prefix,
          narrations: shots.map((s) => s.narration).filter(Boolean),
        }),
      });
      const data = await r.json();
      if (!r.ok) throw new Error(data.error || `HTTP ${r.status}`);
      if (data.tags) setBgmTags(data.tags);
      if (data.bpm) setBgmBpm(data.bpm);
      pushToast(`已用 ${data.model || 'DeepSeek'} 匹配配乐风格`, 'success');
    } catch (e) {
      pushToast(e.message, 'error');
    } finally {
      setSuggestingBgm(false);
    }
  };

  const handleGenerateBgm = async () => {
    const cleanTags = bgmTags.trim();
    if (!cleanTags) {
      pushToast('请先输入或匹配配乐风格描述', 'error');
      return;
    }
    setGeneratingBgm(true);
    try {
      const r = await fetch('/api/bgm/generate', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          project_id: projectId || '',
          tags: cleanTags,
          lyrics: '[Instrumental]',
          duration: bgmDuration,
          bpm: bgmBpm,
          seed: randomSeed(),
        }),
      });
      const data = await r.json();
      if (!r.ok) throw new Error(data.error || `HTTP ${r.status}`);

      clearInterval(bgmTimerRef.current);
      const pollBgm = async () => {
        try {
          const sr = await fetch(`/api/status/${data.job_id}`);
          const sj = await sr.json();
          if (sj.status === 'done') {
            clearInterval(bgmTimerRef.current);
            setGeneratingBgm(false);
            const fname = (sj.results || [])[0];
            await fetchLists();
            if (fname) {
              setBgmFilename(fname);
              pushToast(`AI 配乐已生成并选用：${fname}`, 'success');
            } else {
              pushToast('配乐生成完成', 'success');
            }
            refreshHealth();
          } else if (sj.status === 'failed' || sj.status === 'interrupted') {
            clearInterval(bgmTimerRef.current);
            setGeneratingBgm(false);
            pushToast(`AI 配乐失败：${sj.error || '未知错误'}`, 'error');
          }
        } catch (err) {
          clearInterval(bgmTimerRef.current);
          setGeneratingBgm(false);
          pushToast(`查询配乐进度失败：${err.message}`, 'error');
        }
      };

      bgmTimerRef.current = setInterval(pollBgm, 1500);
      pollBgm();
    } catch (e) {
      setGeneratingBgm(false);
      pushToast(`提交 AI 配乐失败：${e.message}`, 'error');
    }
  };

  const effectiveDialogueMode = (list) => {
    const dm = stateRef.current.dialogueMode || 'narration';
    if (dm !== 'narration') return dm;
    return (list || []).some((s) => (s.dialogue || '').trim()) ? 'dialogue_en' : 'narration';
  };

  const applyCompiledShots = useCallback((compiled, compileMode = 'compile') => {
    if (!Array.isArray(compiled) || !compiled.length) return stateRef.current.shots || [];
    const byUid = Object.fromEntries(compiled.map((c) => [c.uid, c]));
    const apply = (list) =>
      list.map((s) => {
        const c = byUid[s.uid];
        if (!c) return s;
        if (compileMode === 'extract_zh') return c.scene_zh ? { ...s, sceneZh: c.scene_zh } : s;
        const stillSame = (c.scene_zh ?? s.sceneZh) === (s.sceneZh || '');
        return {
          ...s,
          prompt: c.prompt ?? s.prompt,
          videoPrompt: c.video_prompt ?? s.videoPrompt,
          dialogue: c.dialogue ?? s.dialogue,
          duration: Math.max(Number(s.duration) || 0, Number(c.recommended_duration) || 0) || s.duration,
          promptDirty: stillSame ? false : true,
        };
      });
    const merged = apply(stateRef.current.shots || []);
    stateRef.current = { ...stateRef.current, shots: merged };
    setShots(apply);
    return merged;
  }, []);

  const compileShots = async (uids, compileMode = 'compile', { silent = false } = {}) => {
    const cur = stateRef.current.shots || [];
    const targets = cur.filter((s) => uids.includes(s.uid));
    if (!targets.length) return cur;
    setCompilingUids((prev) => [...new Set([...prev, ...uids])]);
    try {
      const r = await fetch('/api/llm/compile-shots', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          project_id: stateRef.current.projectId || '',
          prefix: stateRef.current.prefix || '',
          ref_images: stateRef.current.refImages || [],
          dialogue_mode: effectiveDialogueMode(targets),
          mode: compileMode,
          shots: targets.map((s) => ({
            uid: s.uid,
            scene_zh: s.sceneZh || '',
            dialogue: s.dialogue || '',
            narration: s.narration || '',
            duration: Number(s.duration) || 5,
            motion: s.motion || '',
            prompt: s.prompt || '',
            video_prompt: s.videoPrompt || '',
          })),
        }),
      });
      const data = await r.json();
      if (!r.ok) throw new Error(data.error || `HTTP ${r.status}`);
      const merged = applyCompiledShots(data.shots || [], compileMode);
      scheduleSave();
      if (!silent) {
        const warns = (data.shots || []).flatMap((x) => x.warnings || []);
        pushToast(
          compileMode === 'extract_zh'
            ? '已提取中文画面描述'
            : `已按 H3 铁律重编译 ${targets.length} 镜英文提示词${warns.length ? `（${warns[0]}）` : ''}`,
          'success'
        );
      }
      return merged;
    } catch (e) {
      pushToast(`编译失败：${e.message}`, 'error');
      return null;
    } finally {
      setCompilingUids((prev) => prev.filter((u) => !uids.includes(u)));
    }
  };

  // 生图前自动编译：目标镜头含 promptDirty 时先同步英文提示词（未配置 LLM 时跳过）
  const ensureCompiledForImages = async (list) => {
    const dirty = list.filter((s) => s.promptDirty);
    if (!dirty.length || !health?.llm_configured) return stateRef.current.shots || list;
    return compileShots(
      dirty.map((s) => s.uid),
      'compile',
      { silent: true }
    );
  };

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

  const readyCount = shots.filter((s) => Boolean(s.filename || s.videoFilename)).length;
  const ttsCount = shots.filter((s) => Boolean(s.ttsFilename)).length;
  const nativeSpeech = isH3NativeSpeech(mode, videoProvider);
  // 已有声音的镜头数（TTS 旁白 + H3 角色原声）
  const voicedCount = shots.filter((s) => isVoiced(s, nativeSpeech)).length;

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
    [applyProjectRecord, pushToast, restoreCompositionForProject]
  );

  const navigateHome = useCallback((updateHistory = true) => {
    setActiveView('home');
    if (updateHistory) pushBrowserPath('/');
  }, []);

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
    [saveProjectNow]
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
  }, [openProjectById]);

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
  }, [aspectValue, buildShot, fetchLists, homeCreationMode, pushToast, saveProjectNow, seed]);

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
    [openProjectById]
  );

  const updateShotPrompt = (uid, val) => {
    setShots((prev) => prev.map((s) => (s.uid === uid ? { ...s, prompt: val } : s)));
    scheduleSave();
  };

  const updateShotVideoPrompt = (uid, val) => {
    setShots((prev) => prev.map((s) => (s.uid === uid ? { ...s, videoPrompt: val } : s)));
    scheduleSave();
  };

  const updateShotDialogue = (uid, val) => {
    const clean = val || '';
    const langHint = dialogueMode === 'dialogue_zh' ? 'zh' : 'en';
    setShots((prev) =>
      prev.map((s) =>
        s.uid === uid
          ? {
              ...s,
              dialogue: clean,
              dialogueLang: s.dialogueLang || langHint,
              promptDirty: clean.trim() !== (s.dialogue || '').trim() ? true : s.promptDirty,
              ...(clean.trim() && mode === 'video' ? { ttsFilename: '', ttsDuration: 0 } : {}),
            }
          : s
      )
    );
    scheduleSave();
  };

  const updateShotSceneZh = (uid, val) => {
    setShots((prev) => prev.map((s) => (s.uid === uid ? { ...s, sceneZh: val, promptDirty: true } : s)));
    scheduleSave();
  };

  const updateShotNarration = (uid, val) => {
    setShots((prev) =>
      prev.map((s) =>
        s.uid === uid ? { ...s, narration: val, ttsFilename: '', ttsDuration: 0 } : s
      )
    );
    scheduleSave();
  };

  const updateAllNarrations = (lines) => {
    setShots((prev) =>
      prev.map((s, idx) => {
        const nextText = typeof lines[idx] === 'string' ? lines[idx].trim() : s.narration;
        if (nextText === (s.narration || '')) return s;
        return { ...s, narration: nextText, ttsFilename: '', ttsDuration: 0 };
      })
    );
    scheduleSave();
  };

  const updateShotMotion = (uid, val) => {
    setShots((prev) => prev.map((s) => (s.uid === uid ? { ...s, motion: val } : s)));
    scheduleSave();
  };

  const updateShotDuration = (uid, val) => {
    setShots((prev) => prev.map((s) => (s.uid === uid ? { ...s, duration: val } : s)));
    scheduleSave();
  };

  const moveShotUp = (idx) => {
    if (idx === 0) return;
    setShots((prev) => {
      const next = [...prev];
      [next[idx - 1], next[idx]] = [next[idx], next[idx - 1]];
      return next;
    });
    scheduleSave();
  };

  const moveShotDown = (idx) => {
    setShots((prev) => {
      if (idx >= prev.length - 1) return prev;
      const next = [...prev];
      [next[idx], next[idx + 1]] = [next[idx + 1], next[idx]];
      return next;
    });
    scheduleSave();
  };

  const duplicateShot = (idx, shot) => {
    setShots((prev) => {
      const clone = {
        ...buildShot(shot.prompt, idx + 1, shot.narration || ''),
        videoPrompt: shot.videoPrompt || '',
        dialogue: shot.dialogue || '',
        dialogueLang: shot.dialogueLang || '',
        sceneZh: shot.sceneZh || '',
        promptDirty: Boolean(shot.promptDirty),
        motion: shot.motion || MOTION_CYCLE[(idx + 1) % MOTION_CYCLE.length],
        duration: shot.duration || 4,
      };
      const next = [...prev];
      next.splice(idx + 1, 0, clone);
      return next;
    });
    scheduleSave();
  };

  const deleteShot = (uid) => {
    setShots((prev) => prev.filter((s) => s.uid !== uid));
    scheduleSave();
  };

  const addShot = () => {
    setShots((prev) => [...prev, buildShot('', prev.length)]);
    scheduleSave();
  };

  const handleUploadRefImage = async (file) => {
    if (refImages.length >= 5) {
      pushToast('最多上传 5 张角色参考图', 'info');
      return;
    }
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
      const nextItem = {
        id: `ref_${Date.now().toString(36)}`,
        name: `角色${refImages.length + 1}`,
        filename: data.filename,
      };
      const nextRefs = [...refImages, nextItem];
      stateRef.current = { ...stateRef.current, refImages: nextRefs };
      setRefImages(nextRefs);
      if (health?.kontext_ready) {
        manualEngineRef.current = false;
        setImageEngine('kontext');
      }
      await saveProjectNow({ ...stateRef.current, refImages: nextRefs });
      pushToast(`已添加角色参考图：${nextItem.name}`, 'success');
    } catch (e) {
      pushToast(`上传参考图失败：${e.message}`, 'error');
    }
  };

  const handleRenameRefImage = (idOrIdx, val) => {
    setRefImages((prev) =>
      prev.map((item, idx) =>
        item.id === idOrIdx || idx === idOrIdx ? { ...item, name: val } : item
      )
    );
    scheduleSave();
  };

  const handleRemoveRefImage = (idOrIdx) => {
    setRefImages((prev) => prev.filter((item, idx) => item.id !== idOrIdx && idx !== idOrIdx));
    scheduleSave();
  };

  const handleBindRefVoice = async (idOrIdx, file, { start = 0, duration = 10 } = {}) => {
    const key = String(idOrIdx);
    setBindingVoiceKey(key);
    try {
      const buf = await file.arrayBuffer();
      const qs = new URLSearchParams({
        start: String(Math.max(0, Number(start) || 0)),
        duration: String(Math.max(2, Math.min(25, Number(duration) || 10))),
        denoise: '1',
      });
      const r = await fetch(`/api/extract-ref-voice?${qs.toString()}`, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/octet-stream',
          'X-Filename': encodeURIComponent(file.name),
        },
        body: buf,
      });
      const data = await r.json();
      if (!r.ok) throw new Error(data.error || `HTTP ${r.status}`);

      const curRefs = stateRef.current.refImages || [];
      let roleLabel = '角色';
      const nextRefs = curRefs.map((item, idx) => {
        if (item.id === idOrIdx || idx === idOrIdx) {
          roleLabel = item.name || `角色${idx + 1}`;
          return {
            ...item,
            audioFilename: data.filename,
            audioDuration: data.duration || 0,
          };
        }
        return item;
      });
      const nextDm =
        !manualDialogueRef.current && stateRef.current.dialogueMode === 'narration'
          ? 'dialogue_en'
          : stateRef.current.dialogueMode || 'narration';
      stateRef.current = { ...stateRef.current, refImages: nextRefs, dialogueMode: nextDm };
      setRefImages(nextRefs);
      if (nextDm !== dialogueMode) setDialogueMode(nextDm);
      if (mode === 'video' && health?.h3_ref2v_ready) {
        manualVideoProvRef.current = false;
        setVideoProvider('local_r2v');
      }
      await saveProjectNow({ ...stateRef.current, refImages: nextRefs, dialogueMode: nextDm });
      pushToast(`已绑定「${roleLabel}」原声样本（${data.duration}s，已做人声降噪）`, 'success');
    } catch (e) {
      pushToast(`绑定角色原声失败：${e.message}`, 'error');
    } finally {
      setBindingVoiceKey('');
    }
  };

  const toggleActorInProject = async (actor) => {
    if (!actor) return;
    const curRefs = stateRef.current.refImages || [];
    const matchActor = (r) =>
      r.actorId === actor.id || Boolean(actor.imageFilename && r.filename === actor.imageFilename);
    const mounted = curRefs.some(matchActor);
    let nextRefs;
    if (mounted) {
      nextRefs = curRefs.filter((r) => !matchActor(r));
    } else {
      if (curRefs.length >= 5) {
        pushToast('当前项目最多挂载 5 位演员', 'info');
        return;
      }
      if (!actor.imageFilename) {
        pushToast('该演员还没有定妆照，无法挂载', 'error');
        return;
      }
      nextRefs = [
        ...curRefs,
        {
          id: `ref_${actor.id}_${Date.now().toString(36)}`,
          name: actor.name,
          filename: actor.imageFilename,
          audioFilename: actor.hasVoice ? actor.audioFilename : '',
          audioDuration: actor.hasVoice ? actor.audioDuration || 0 : 0,
          actorId: actor.id,
          persona: actor.persona || '',
          artStyle: actor.artStyle || '',
        },
      ];
      const styles = new Set(curRefs.map((r) => r.artStyle).filter(Boolean));
      if (actor.artStyle && styles.size && !styles.has(actor.artStyle)) {
        pushToast('提醒：这位演员的画风和本项目已挂载的演员不一致，同一部剧建议统一画风', 'info');
      }
    }
    const anyVoice = nextRefs.some((r) => Boolean(r.audioFilename));
    const nextDm =
      !mounted && anyVoice && !manualDialogueRef.current && stateRef.current.dialogueMode === 'narration'
        ? 'dialogue_en'
        : stateRef.current.dialogueMode || 'narration';
    stateRef.current = { ...stateRef.current, refImages: nextRefs, dialogueMode: nextDm };
    setRefImages(nextRefs);
    if (nextDm !== dialogueMode) setDialogueMode(nextDm);
    await saveProjectNow({ ...stateRef.current, refImages: nextRefs, dialogueMode: nextDm });
    pushToast(mounted ? `已把「${actor.name}」移出本项目` : `已挂载演员「${actor.name}」`, mounted ? 'info' : 'success');
  };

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
  }, [activeStep, fetchAssets, openProjectById, saveProjectNow]);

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
    [resumeBatchPolling]
  );

  const renderShotFooter = (shot, idx) => (
    <QuickReworkBar key={`rw_${shot.uid}`} shotIndex={idx} onSend={sendAgentFromShot} disabled={!projectId} />
  );

  const handleClearRefVoice = (idOrIdx) => {
    setRefImages((prev) =>
      prev.map((item, idx) =>
        item.id === idOrIdx || idx === idOrIdx
          ? { ...item, audioFilename: '', audioDuration: 0 }
          : item
      )
    );
    scheduleSave();
  };

  return (
    <div className="min-h-screen bg-[#090d14] text-slate-200">
      <TopBar
        activeView={activeView}
        onGoHome={() => navigateHome(true)}
        onResumeStudio={() => navigateStep(activeStep)}
        hasActiveProject={Boolean(projectId) && shots.length > 0}
        title={title}
        onTitleChange={(v) => {
          setTitle(v);
          scheduleSave();
        }}
        saveState={saveState}
        health={health}
        gpuProgress={gpuProgress}
        onOpenHistory={() => setDrawerOpen(true)}
        historyCount={historyProjects.length + historyComps.length}
        onOpenAssets={() => setAssetModalOpen(true)}
        onRefreshHealth={refreshHealth}
      />

      <AssetLibraryModal
        open={assetModalOpen}
        onClose={() => setAssetModalOpen(false)}
        actors={actors}
        sfxList={sfxList}
        refImages={refImages}
        canEditProject={activeView === 'studio' && Boolean(projectId)}
        onToggleActor={toggleActorInProject}
        onRefresh={fetchAssets}
      />

      {activeView === 'home' ? (
        <HomePage
          creationMode={homeCreationMode}
          onCreationModeChange={setHomeCreationMode}
          videoWorkflowLoaded={Boolean(health?.video_workflow_loaded)}
          storyIdea={storyIdea}
          onStoryIdeaChange={setStoryIdea}
          storyPlanMode={storyPlanMode}
          onStoryPlanModeChange={setStoryPlanMode}
          aiTargetDuration={aiTargetDuration}
          onAiTargetDurationChange={setAiTargetDuration}
          aiShotCount={aiShotCount}
          onAiShotCountChange={setAiShotCount}
          aspectValue={aspectValue}
          onAspectChange={setAspectValue}
          narrationStyle={narrationStyle}
          onNarrationStyleChange={setNarrationStyle}
          visualStyle={homeVisualStyle}
          onVisualStyleChange={setHomeVisualStyle}
          llmConfigured={Boolean(health?.llm_configured)}
          generatingStoryboard={generatingStoryboard}
          onStartWithAi={() => handleGenerateStoryboard({ source: 'home' })}
          onCreateBlank={createBlankProject}
          projects={historyProjects}
          compositions={historyComps}
          onOpenProject={(pid) => openProjectById(pid)}
          onDeleteProject={async (pid) => {
            const r = await fetch(`/api/projects/${encodeURIComponent(pid)}`, { method: 'DELETE' });
            if (r.ok) {
              if (pid === projectId) setProjectId(null);
              fetchLists();
              pushToast('已删除项目记录', 'info');
            }
          }}
          onPlayComposition={handlePlayComposition}
          onDeleteComposition={async (cid) => {
            const r = await fetch(`/api/compositions/${encodeURIComponent(cid)}`, { method: 'DELETE' });
            if (r.ok) {
              fetchLists();
              pushToast('已删除成片及磁盘文件', 'info');
            }
          }}
        />
      ) : (
        <div className={agentOpen ? 'lg:pr-[380px] transition-[padding]' : 'transition-[padding]'}>
          <StudioStepper
            activeStep={activeStep}
            onStepChange={navigateStep}
            onGoHome={() => navigateHome(true)}
            mode={mode}
            shotCount={shots.length}
            readyCount={readyCount}
            ttsCount={voicedCount}
            hasVideo={Boolean(composeState.videoUrl)}
          />

          {activeStep === 1 ? (
            <StepOneScript
              mode={mode}
              onModeChange={(m) => {
                setMode(m);
                scheduleSave();
              }}
              title={title}
              onTitleChange={(v) => {
                setTitle(v);
                scheduleSave();
              }}
              storyIdea={storyIdea}
              onStoryIdeaChange={setStoryIdea}
              storyPlanMode={storyPlanMode}
              onStoryPlanModeChange={setStoryPlanMode}
              aiTargetDuration={aiTargetDuration}
              onAiTargetDurationChange={setAiTargetDuration}
              aiShotCount={aiShotCount}
              onAiShotCountChange={setAiShotCount}
              generatingStoryboard={generatingStoryboard}
              onGenerateStoryboard={() => handleGenerateStoryboard({ source: 'step1' })}
              llmConfigured={Boolean(health?.llm_configured)}
              prefix={prefix}
              onPrefixChange={(v) => {
                setPrefix(v);
                scheduleSave();
              }}
              customChips={customChips}
              onAddCustomChip={(label, chipPrefix) => {
                const next = [...customChips, { label, prefix: chipPrefix }];
                setCustomChips(next);
                localStorage.setItem(CUSTOM_CHIPS_KEY, JSON.stringify(next));
                pushToast(`已保存风格胶囊「${label}」`, 'success');
              }}
              onRemoveCustomChip={(idx) => {
                const next = customChips.filter((_, i) => i !== idx);
                setCustomChips(next);
                localStorage.setItem(CUSTOM_CHIPS_KEY, JSON.stringify(next));
                pushToast('已移除自定义胶囊', 'info');
              }}
              aspectValue={aspectValue}
              onAspectChange={(v) => {
                setAspectValue(v);
                scheduleSave();
              }}
              seed={seed}
              onSeedChange={(v) => {
                setSeed(v);
                scheduleSave();
              }}
              onRandomSeed={() => {
                setSeed(randomSeed());
                scheduleSave();
              }}
              autoRandomize={autoRandomize}
              onAutoRandomizeChange={setAutoRandomize}
              negativePrompt={negativePrompt}
              onNegativeChange={(v) => {
                setNegativePrompt(v);
                scheduleSave();
              }}
              narrationStyle={narrationStyle}
              onNarrationStyleChange={setNarrationStyle}
              dialogueMode={dialogueMode}
              onDialogueModeChange={(val) => {
                manualDialogueRef.current = true;
                setDialogueMode(val);
                scheduleSave();
              }}
              generatingNarration={generatingNarration}
              onGenerateNarration={handleGenerateNarration}
              shots={shots}
              onAddShot={addShot}
              onChangeShotPrompt={updateShotPrompt}
              onChangeShotVideoPrompt={updateShotVideoPrompt}
              onChangeShotSceneZh={updateShotSceneZh}
              onChangeShotDuration={updateShotDuration}
              onChangeShotMotion={updateShotMotion}
              onCompileShot={(uid, m) => compileShots([uid], m)}
              compilingUids={compilingUids}
              renderShotFooter={renderShotFooter}
              onChangeShotDialogue={updateShotDialogue}
              onChangeShotNarration={updateShotNarration}
              onChangeAllNarrations={updateAllNarrations}
              onMoveShotUp={moveShotUp}
              onMoveShotDown={moveShotDown}
              onDuplicateShot={(idx) => duplicateShot(idx, shots[idx])}
              onDeleteShot={deleteShot}
              onNextStep={() => navigateStep(2)}
              refImages={refImages}
              onUploadRefImage={handleUploadRefImage}
              onRenameRefImage={handleRenameRefImage}
              onRemoveRefImage={handleRemoveRefImage}
              onBindRefVoice={handleBindRefVoice}
              onClearRefVoice={handleClearRefVoice}
              bindingVoiceKey={bindingVoiceKey}
              actors={actors}
              onToggleActor={toggleActorInProject}
              onOpenAssetLibrary={() => setAssetModalOpen(true)}
              kontextReady={Boolean(health?.kontext_ready)}
              h3Ref2vReady={Boolean(health?.h3_ref2v_ready)}
            />
          ) : activeStep === 2 ? (
            <StepTwoProduction
              shots={shots}
              aspect={aspect}
              mode={mode}
              dialogueMode={dialogueMode}
              viewMode={viewMode}
              onViewModeChange={setViewMode}
              ttsVoice={ttsVoice}
              onTtsVoiceChange={setTtsVoice}
              ttsVoices={health?.tts_voices}
              ttsConfigured={Boolean(health?.tts_configured)}
              ttsProvider={health?.tts_provider}
              generatingTts={generatingTts}
              ttsBusyUid={ttsBusyUid}
              onGenerateTtsAll={() => handleGenerateTts(null)}
              onGenerateTtsMissing={() => handleGenerateTts({ onlyMissing: true })}
              onGenerateTtsSingle={(uid) => handleGenerateTts(uid)}
              batchRunning={batchRunning}
              gpuProgress={gpuProgress}
              onProduceMissing={() => handleProduceAll({ onlyMissingImages: true })}
              onProduceAll={() => handleProduceAll({ onlyMissingImages: false })}
              readyCount={readyCount}
              ttsCount={ttsCount}
              onAddShot={addShot}
              onChangePrompt={updateShotPrompt}
              onChangeVideoPrompt={updateShotVideoPrompt}
              onChangeDialogue={updateShotDialogue}
              onChangeNarration={updateShotNarration}
              onChangeMotion={updateShotMotion}
              onChangeDuration={updateShotDuration}
              onChangeSceneZh={updateShotSceneZh}
              onCompileShot={(uid, m) => compileShots([uid], m)}
              compilingUids={compilingUids}
              llmConfigured={Boolean(health?.llm_configured)}
              renderShotFooter={renderShotFooter}
              onMoveUp={moveShotUp}
              onMoveDown={moveShotDown}
              onDuplicate={duplicateShot}
              onDelete={deleteShot}
              onReroll={handleRerollShot}
              videoWorkflowLoaded={Boolean(health?.video_workflow_loaded)}
              kontextReady={Boolean(health?.kontext_ready)}
              h3Ref2vReady={Boolean(health?.h3_ref2v_ready)}
              refImages={refImages}
              imageEngine={imageEngine}
              onImageEngineChange={(val) => {
                manualEngineRef.current = true;
                setImageEngine(val);
              }}
              cloudVideoConfigured={Boolean(health?.cloud_video_configured)}
              cloudVideoModels={health?.cloud_video_models || []}
              videoProvider={videoProvider}
              onVideoProviderChange={(val) => {
                manualVideoProvRef.current = true;
                setVideoProvider(val);
              }}
              cloudVideoModel={cloudVideoModel}
              onCloudVideoModelChange={setCloudVideoModel}
              cloudKeepAudio={cloudKeepAudio}
              onCloudKeepAudioChange={setCloudKeepAudio}
              onGenerateVideoSingle={(uid, useFirstFrame) =>
                handleGenerateVideoSingle(uid, useFirstFrame, null)
              }
              onGenerateRefVideoSingle={(uid) =>
                handleGenerateVideoSingle(uid, false, 'local_r2v')
              }
              onGenerateCloudVideoSingle={(uid, useFirstFrame) =>
                handleGenerateVideoSingle(uid, useFirstFrame, 'bailian')
              }
              onToggleUseVideo={toggleShotUseVideo}
              onUploadImage={handleUploadShotImage}
              onPreview={setLightboxSrc}
              onPrevStep={() => navigateStep(1)}
              onNextStep={() => navigateStep(3)}
              onBlockedNextStep={(msg) => pushToast(msg, 'info')}
            />
          ) : (
            <StepThreeCompose
              title={title}
              shots={shots}
              aspect={aspect}
              readyCount={readyCount}
              ttsCount={ttsCount}
              h3NativeSpeech={nativeSpeech}
              composeState={composeState}
              onCloseCompose={() => setComposeState((prev) => ({ ...prev, visible: false }))}
              transitionType={transitionType}
              onTransitionTypeChange={(val) => {
                manualTransitionRef.current = true;
                setTransitionType(val);
              }}
              burnSubtitles={burnSubtitles}
              onBurnSubtitlesChange={setBurnSubtitles}
              autoAlignTts={autoAlignTts}
              onAutoAlignTtsChange={setAutoAlignTts}
              keepVideoAudio={keepVideoAudio}
              onKeepVideoAudioChange={setKeepVideoAudio}
              audioFiles={audioFiles}
              bgmFilename={bgmFilename}
              onBgmFilenameChange={setBgmFilename}
              bgmVolume={bgmVolume}
              onBgmVolumeChange={setBgmVolume}
              onUploadAudio={handleUploadAudio}
              bgmTags={bgmTags}
              onBgmTagsChange={setBgmTags}
              bgmBpm={bgmBpm}
              onBgmBpmChange={setBgmBpm}
              bgmDuration={bgmDuration}
              onBgmDurationChange={setBgmDuration}
              suggestingBgm={suggestingBgm}
              onSuggestBgmTags={handleSuggestBgmTags}
              generatingBgm={generatingBgm}
              onGenerateBgm={handleGenerateBgm}
              bgmWorkflowLoaded={Boolean(health?.bgm_workflow_loaded)}
              llmConfigured={Boolean(health?.llm_configured)}
              ttsConfigured={Boolean(health?.tts_configured)}
              ttsVoice={ttsVoice}
              generatingTts={generatingTts}
              onGenerateTtsAll={() => handleGenerateTts({ onlyMissing: true })}
              composing={composing}
              onCompose={handleCompose}
              onChangeMotion={updateShotMotion}
              onChangeDuration={updateShotDuration}
              onPrevStep={() => navigateStep(2)}
            />
          )}
        </div>
      )}
      {activeView === 'studio' && projectId ? (
        <DirectorSidebar
          projectId={projectId}
          open={agentOpen}
          onOpenChange={setAgentOpen}
          request={agentRequest}
          onRequestConsumed={() => setAgentRequest(null)}
          onBeforeSend={() => saveProjectNow()}
          onProjectUpdated={handleAgentProjectUpdated}
          onJobStarted={handleAgentJobStarted}
          onComposeStarted={pollComposeJob}
        />
      ) : null}

      <HistoryDrawer
        open={drawerOpen}
        onClose={() => setDrawerOpen(false)}
        currentProjectId={projectId}
        projects={historyProjects}
        compositions={historyComps}
        onRefresh={fetchLists}
        onOpenProject={(pid) => openProjectById(pid)}
        onDeleteProject={async (pid) => {
          const r = await fetch(`/api/projects/${encodeURIComponent(pid)}`, { method: 'DELETE' });
          if (r.ok) {
            if (pid === projectId) {
              setProjectId(null);
              if (activeView === 'studio') navigateHome(true);
            }
            fetchLists();
            pushToast('已删除项目记录', 'info');
          }
        }}
        onCreateBlankProject={createBlankProject}
        onPlayComposition={handlePlayComposition}
        onDeleteComposition={async (cid) => {
          const r = await fetch(`/api/compositions/${encodeURIComponent(cid)}`, { method: 'DELETE' });
          if (r.ok) {
            fetchLists();
            pushToast('已删除成片及磁盘文件', 'info');
          }
        }}
      />

      <Lightbox src={lightboxSrc} onClose={() => setLightboxSrc('')} />
    </div>
  );
}
