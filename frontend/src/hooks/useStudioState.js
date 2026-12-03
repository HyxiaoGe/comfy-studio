// 项目编辑器的全部状态与 ref（项目字段、分镜、生成进度、弹窗开关等）
import { useCallback, useMemo, useRef, useState } from 'react';
import { useToast } from '../components/ui/ToastProvider';
import { ASPECT_RATIOS, DEFAULT_NEGATIVE_PROMPT, MOTION_CYCLE } from '../data/presets';
import { HEALTH_CACHE_KEY, loadCustomChips, parseAppRoute } from '../lib/appRoute';

export function useStudioState() {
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

  return {
    pushToast,
    uidRef,
    nextUid,
    initRouteRef,
    activeView,
    setActiveView,
    activeStep,
    setActiveStep,
    homeCreationMode,
    setHomeCreationMode,
    mode,
    setMode,
    projectId,
    setProjectId,
    title,
    setTitle,
    storyIdea,
    setStoryIdea,
    storyPlanMode,
    setStoryPlanMode,
    aiTargetDuration,
    setAiTargetDuration,
    aiShotCount,
    setAiShotCount,
    homeVisualStyle,
    setHomeVisualStyle,
    generatingStoryboard,
    setGeneratingStoryboard,
    prefix,
    setPrefix,
    negativePrompt,
    setNegativePrompt,
    seed,
    setSeed,
    autoRandomize,
    setAutoRandomize,
    aspectValue,
    setAspectValue,
    shots,
    setShots,
    customChips,
    setCustomChips,
    saveState,
    setSaveState,
    narrationStyle,
    setNarrationStyle,
    dialogueMode,
    setDialogueMode,
    bindingVoiceKey,
    setBindingVoiceKey,
    generatingNarration,
    setGeneratingNarration,
    ttsVoice,
    setTtsVoice,
    generatingTts,
    setGeneratingTts,
    ttsBusyUid,
    setTtsBusyUid,
    transitionType,
    setTransitionType,
    burnSubtitles,
    setBurnSubtitles,
    autoAlignTts,
    setAutoAlignTts,
    keepVideoAudio,
    setKeepVideoAudio,
    refImages,
    setRefImages,
    imageEngine,
    setImageEngine,
    videoProvider,
    setVideoProvider,
    cloudVideoModel,
    setCloudVideoModel,
    cloudKeepAudio,
    setCloudKeepAudio,
    audioFiles,
    setAudioFiles,
    bgmFilename,
    setBgmFilename,
    bgmVolume,
    setBgmVolume,
    bgmTags,
    setBgmTags,
    bgmBpm,
    setBgmBpm,
    bgmDuration,
    setBgmDuration,
    suggestingBgm,
    setSuggestingBgm,
    generatingBgm,
    setGeneratingBgm,
    health,
    setHealth,
    gpuProgress,
    setGpuProgress,
    batchRunning,
    setBatchRunning,
    composing,
    setComposing,
    composeState,
    setComposeState,
    drawerOpen,
    setDrawerOpen,
    viewMode,
    setViewMode,
    historyProjects,
    setHistoryProjects,
    historyComps,
    setHistoryComps,
    lightboxSrc,
    setLightboxSrc,
    actors,
    setActors,
    sfxList,
    setSfxList,
    assetModalOpen,
    setAssetModalOpen,
    compilingUids,
    setCompilingUids,
    agentOpen,
    setAgentOpen,
    agentRequest,
    setAgentRequest,
    batchTimerRef,
    composeTimerRef,
    bgmTimerRef,
    saveTimerRef,
    initializedRef,
    manualEngineRef,
    manualVideoProvRef,
    manualTransitionRef,
    manualDialogueRef,
    stateRef,
    aspect,
    buildShot,
  };
}
