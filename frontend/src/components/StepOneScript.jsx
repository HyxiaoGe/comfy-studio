// 第一步「创意与剧本」：左侧项目设置（见 step1/），右侧分镜脚本（旁白全文 / 逐镜详情）
import { useEffect, useRef, useState } from 'react';
import ProjectBasics from './step1/ProjectBasics';
import StoryboardGenerator from './step1/StoryboardGenerator';
import StylePrefixPanel from './step1/StylePrefixPanel';
import CastPanel from './step1/CastPanel';
import ShootingSettings from './step1/ShootingSettings';
import ScriptToolbar from './step1/ScriptToolbar';
import OutlineEditor from './step1/OutlineEditor';
import ShotCarousel from './step1/ShotCarousel';

export default function StepOneScript({
  mode = 'storyboard',
  onModeChange,
  title,
  onTitleChange,
  storyIdea,
  onStoryIdeaChange,
  storyPlanMode,
  onStoryPlanModeChange,
  aiTargetDuration,
  onAiTargetDurationChange,
  aiShotCount,
  onAiShotCountChange,
  generatingStoryboard,
  onGenerateStoryboard,
  llmConfigured,
  prefix,
  onPrefixChange,
  customChips,
  onAddCustomChip,
  onRemoveCustomChip,
  aspectValue,
  onAspectChange,
  seed,
  onSeedChange,
  onRandomSeed,
  autoRandomize,
  onAutoRandomizeChange,
  negativePrompt,
  onNegativeChange,
  narrationStyle,
  onNarrationStyleChange,
  dialogueMode = 'narration',
  onDialogueModeChange,
  generatingNarration,
  onGenerateNarration,
  shots,
  onAddShot,
  onChangeShotPrompt,
  onChangeShotVideoPrompt,
  onChangeShotSceneZh,
  onChangeShotDuration,
  onChangeShotMotion,
  onCompileShot,
  compilingUids = [],
  renderShotFooter,
  onChangeShotDialogue,
  onChangeShotNarration,
  onChangeAllNarrations,
  onMoveShotUp,
  onMoveShotDown,
  onDuplicateShot,
  onDeleteShot,
  onNextStep,
  refImages = [],
  onUploadRefImage,
  onRenameRefImage,
  onRemoveRefImage,
  onBindRefVoice,
  onClearRefVoice,
  bindingVoiceKey = '',
  actors = [],
  onToggleActor,
  onOpenAssetLibrary,
  kontextReady = false,
  h3Ref2vReady = false,
}) {
  const refInputRef = useRef(null);
  const voiceInputRef = useRef(null);
  const voiceTargetRef = useRef(null);
  const voiceAudioRef = useRef(null);
  const [playingVoiceKey, setPlayingVoiceKey] = useState('');
  const [sliceStart, setSliceStart] = useState(0);
  const [sliceDuration, setSliceDuration] = useState(10);
  const [chipName, setChipName] = useState('');
  const [castGenre, setCastGenre] = useState('全部');
  const [viewMode, setViewMode] = useState(() => (shots.length >= 8 ? 'outline' : 'detail'));
  const [activeIndex, setActiveIndex] = useState(0);
  const [dragOffset, setDragOffset] = useState(0);
  const [outlineText, setOutlineText] = useState(() =>
    shots.map((s) => (s.narration || '').replace(/\n+/g, ' ').trim()).join('\n')
  );
  const [copiedOutline, setCopiedOutline] = useState(false);
  const manualViewRef = useRef(false);
  const outlineEditingRef = useRef(false);
  const pointerStartRef = useRef(null);
  const wheelLockRef = useRef(0);

  const shotsOutlineKey = shots.map((s) => `${s.uid}:${s.narration || ''}`).join('\u0001');
  const safeIndex = shots.length > 0 ? Math.max(0, Math.min(shots.length - 1, activeIndex)) : 0;

  useEffect(() => {
    if (!manualViewRef.current) {
      setViewMode(shots.length >= 8 ? 'outline' : 'detail');
    }
  }, [shots.length]);

  useEffect(() => {
    return () => {
      if (voiceAudioRef.current) {
        voiceAudioRef.current.pause();
        voiceAudioRef.current = null;
      }
    };
  }, []);

  const togglePlayRefVoice = (key, filename) => {
    if (!filename) return;
    if (playingVoiceKey === key && voiceAudioRef.current) {
      voiceAudioRef.current.pause();
      voiceAudioRef.current.currentTime = 0;
      setPlayingVoiceKey('');
      return;
    }
    if (voiceAudioRef.current) voiceAudioRef.current.pause();
    const audio = new Audio(`/audio/${encodeURIComponent(filename)}`);
    voiceAudioRef.current = audio;
    audio.onended = () => setPlayingVoiceKey('');
    audio.onerror = () => setPlayingVoiceKey('');
    audio
      .play()
      .then(() => setPlayingVoiceKey(key))
      .catch(() => setPlayingVoiceKey(''));
  };

  useEffect(() => {
    if (activeIndex >= shots.length && shots.length > 0) {
      setActiveIndex(shots.length - 1);
    }
  }, [activeIndex, shots.length]);

  useEffect(() => {
    if (!outlineEditingRef.current) {
      setOutlineText(shots.map((s) => (s.narration || '').replace(/\n+/g, ' ').trim()).join('\n'));
    }
    // shotsOutlineKey 由 shots 的旁白派生：只在旁白变化时重排大纲，其他字段变化不打断正在编辑的大纲
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [shotsOutlineKey, viewMode]);

  useEffect(() => {
    if (viewMode !== 'detail' || shots.length <= 1) return;
    const onKeyDown = (e) => {
      const tag = (e.target?.tagName || '').toLowerCase();
      if (tag === 'textarea' || tag === 'input') return;
      if (e.key === 'ArrowLeft') {
        setActiveIndex((i) => (i - 1 + shots.length) % shots.length);
      } else if (e.key === 'ArrowRight') {
        setActiveIndex((i) => (i + 1) % shots.length);
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [viewMode, shots.length]);

  const outlineLines = outlineText.split('\n');
  const totalChars = outlineText.replace(/\s+/g, '').length;

  const handleOutlineChange = (val) => {
    setOutlineText(val);
    const lines = val.split('\n');
    const cleanLines =
      lines.length === shots.length ? lines : lines.filter((l) => l.trim().length > 0);
    onChangeAllNarrations(cleanLines);
  };

  const handleCopyOutline = async () => {
    const clean = outlineText.trim();
    if (!clean) return;
    try {
      await navigator.clipboard.writeText(clean);
      setCopiedOutline(true);
      setTimeout(() => setCopiedOutline(false), 1400);
    } catch {
      // ignore
    }
  };

  const handleSaveChip = () => {
    const clean = chipName.trim();
    if (!clean || !prefix.trim()) return;
    onAddCustomChip(clean, prefix.trim());
    setChipName('');
  };

  const handleSlidePointerDown = (e) => {
    if (e.target?.closest?.('textarea, input, button, [role="button"], a')) return;
    pointerStartRef.current = { x: e.clientX, y: e.clientY, pointerId: e.pointerId };
    try {
      e.currentTarget.setPointerCapture(e.pointerId);
    } catch {
      // ignore
    }
  };

  const handleSlidePointerMove = (e) => {
    const st = pointerStartRef.current;
    if (!st) return;
    const dx = e.clientX - st.x;
    const dy = e.clientY - st.y;
    if (Math.abs(dx) > Math.abs(dy) && Math.abs(dx) > 6) {
      setDragOffset(Math.max(-64, Math.min(64, dx * 0.6)));
    }
  };

  const handleSlidePointerEnd = (e) => {
    const st = pointerStartRef.current;
    pointerStartRef.current = null;
    if (!st) {
      setDragOffset(0);
      return;
    }
    const dx = e.clientX - st.x;
    const dy = e.clientY - st.y;
    if (Math.abs(dx) > 42 && Math.abs(dx) > Math.abs(dy) * 1.1 && shots.length > 1) {
      if (dx < 0) {
        setActiveIndex((safeIndex + 1) % shots.length);
      } else if (dx > 0) {
        setActiveIndex((safeIndex - 1 + shots.length) % shots.length);
      }
    }
    setDragOffset(0);
  };

  const handleSlideWheel = (e) => {
    if (shots.length <= 1 || Math.abs(e.deltaX) < 30 || Math.abs(e.deltaX) <= Math.abs(e.deltaY)) return;
    const now = Date.now();
    if (now - wheelLockRef.current < 360) return;
    wheelLockRef.current = now;
    if (e.deltaX > 0) {
      setActiveIndex((safeIndex + 1) % shots.length);
    } else if (e.deltaX < 0) {
      setActiveIndex((safeIndex - 1 + shots.length) % shots.length);
    }
  };

  const isOutline = viewMode === 'outline';
  const activeShot = shots[safeIndex];

  return (
    <main className="max-w-[1440px] mx-auto px-4 lg:px-6 py-5 grid grid-cols-1 lg:grid-cols-[410px_minmax(0,1fr)] gap-5 items-stretch">
      {/* Left: AI Script Generator + Visual DNA */}
      <aside className="rounded-2xl border border-slate-800/90 bg-[#111827]/95 p-4 space-y-4 shadow-xl shadow-black/30 h-full">
        {/* Project Title & Mode */}
        <ProjectBasics
          mode={mode}
          onModeChange={onModeChange}
          onTitleChange={onTitleChange}
          title={title}
        />

        {/* AI Full Storyboard Card */}
        <StoryboardGenerator
          aiShotCount={aiShotCount}
          aiTargetDuration={aiTargetDuration}
          dialogueMode={dialogueMode}
          generatingStoryboard={generatingStoryboard}
          llmConfigured={llmConfigured}
          onAiShotCountChange={onAiShotCountChange}
          onAiTargetDurationChange={onAiTargetDurationChange}
          onDialogueModeChange={onDialogueModeChange}
          onGenerateStoryboard={onGenerateStoryboard}
          onStoryIdeaChange={onStoryIdeaChange}
          onStoryPlanModeChange={onStoryPlanModeChange}
          storyIdea={storyIdea}
          storyPlanMode={storyPlanMode}
        />

        {/* Common Style & Character Prefix */}
        <StylePrefixPanel
          chipName={chipName}
          customChips={customChips}
          handleSaveChip={handleSaveChip}
          onPrefixChange={onPrefixChange}
          onRemoveCustomChip={onRemoveCustomChip}
          prefix={prefix}
          refImages={refImages}
          setChipName={setChipName}
        />

        {/* Character Reference Images (for Role Crossing / FLUX.1 Kontext & H3 Ref2VA) */}
        <CastPanel
          actors={actors}
          bindingVoiceKey={bindingVoiceKey}
          castGenre={castGenre}
          h3Ref2vReady={h3Ref2vReady}
          kontextReady={kontextReady}
          onBindRefVoice={onBindRefVoice}
          onClearRefVoice={onClearRefVoice}
          onOpenAssetLibrary={onOpenAssetLibrary}
          onRemoveRefImage={onRemoveRefImage}
          onRenameRefImage={onRenameRefImage}
          onToggleActor={onToggleActor}
          onUploadRefImage={onUploadRefImage}
          playingVoiceKey={playingVoiceKey}
          refImages={refImages}
          refInputRef={refInputRef}
          setCastGenre={setCastGenre}
          setSliceDuration={setSliceDuration}
          setSliceStart={setSliceStart}
          sliceDuration={sliceDuration}
          sliceStart={sliceStart}
          togglePlayRefVoice={togglePlayRefVoice}
          voiceInputRef={voiceInputRef}
          voiceTargetRef={voiceTargetRef}
        />

        {/* Aspect Ratio */}
        <ShootingSettings
          aspectValue={aspectValue}
          autoRandomize={autoRandomize}
          negativePrompt={negativePrompt}
          onAspectChange={onAspectChange}
          onAutoRandomizeChange={onAutoRandomizeChange}
          onNegativeChange={onNegativeChange}
          onRandomSeed={onRandomSeed}
          onSeedChange={onSeedChange}
          seed={seed}
        />
      </aside>

      {/* Right: Top Toolbar + Full Narration Textbox OR Paginated Swipeable Carousel */}
      <section className="min-w-0 flex flex-col gap-3 h-full">
        <ScriptToolbar
          generatingNarration={generatingNarration}
          isOutline={isOutline}
          llmConfigured={llmConfigured}
          manualViewRef={manualViewRef}
          mode={mode}
          narrationStyle={narrationStyle}
          onAddShot={onAddShot}
          onGenerateNarration={onGenerateNarration}
          onNarrationStyleChange={onNarrationStyleChange}
          onNextStep={onNextStep}
          safeIndex={safeIndex}
          setActiveIndex={setActiveIndex}
          setViewMode={setViewMode}
          shots={shots}
          viewMode={viewMode}
        />

        {isOutline ? (
          <OutlineEditor
            copiedOutline={copiedOutline}
            handleCopyOutline={handleCopyOutline}
            handleOutlineChange={handleOutlineChange}
            outlineEditingRef={outlineEditingRef}
            outlineLines={outlineLines}
            outlineText={outlineText}
            setOutlineText={setOutlineText}
            shots={shots}
            totalChars={totalChars}
          />
        ) : (
          <ShotCarousel
            activeShot={activeShot}
            compilingUids={compilingUids}
            dialogueMode={dialogueMode}
            dragOffset={dragOffset}
            handleSlidePointerDown={handleSlidePointerDown}
            handleSlidePointerEnd={handleSlidePointerEnd}
            handleSlidePointerMove={handleSlidePointerMove}
            handleSlideWheel={handleSlideWheel}
            llmConfigured={llmConfigured}
            mode={mode}
            onChangeShotDialogue={onChangeShotDialogue}
            onChangeShotDuration={onChangeShotDuration}
            onChangeShotMotion={onChangeShotMotion}
            onChangeShotNarration={onChangeShotNarration}
            onChangeShotPrompt={onChangeShotPrompt}
            onChangeShotSceneZh={onChangeShotSceneZh}
            onChangeShotVideoPrompt={onChangeShotVideoPrompt}
            onCompileShot={onCompileShot}
            onDeleteShot={onDeleteShot}
            onDuplicateShot={onDuplicateShot}
            onMoveShotDown={onMoveShotDown}
            onMoveShotUp={onMoveShotUp}
            refImages={refImages}
            renderShotFooter={renderShotFooter}
            safeIndex={safeIndex}
            setActiveIndex={setActiveIndex}
            shots={shots}
          />
        )}
      </section>
    </main>
  );
}
