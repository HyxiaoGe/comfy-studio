import AssetLibraryModal from './components/AssetLibraryModal';
import DirectorSidebar from './components/DirectorSidebar';
import HistoryDrawer from './components/HistoryDrawer';
import HomePage from './components/HomePage';
import Lightbox from './components/Lightbox';
import StepOneScript from './components/StepOneScript';
import StepThreeCompose from './components/StepThreeCompose';
import StepTwoProduction from './components/StepTwoProduction';
import StudioStepper from './components/StudioStepper';
import TopBar from './components/TopBar';
import { CUSTOM_CHIPS_KEY } from './data/presets';
import { isH3NativeSpeech, isVoiced } from './data/tts';
import { randomSeed } from './lib/appRoute';
import { useStudioState } from './hooks/useStudioState';
import { useProjectPersistence } from './hooks/useProjectPersistence';
import { useStoryboard } from './hooks/useStoryboard';
import { useHealth } from './hooks/useHealth';
import { useJobPolling } from './hooks/useJobPolling';
import { useAppInit } from './hooks/useAppInit';
import { useAudioProduction } from './hooks/useAudioProduction';
import { usePromptCompile } from './hooks/usePromptCompile';
import { useShotProduction } from './hooks/useShotProduction';
import { useCompose } from './hooks/useCompose';
import { useNavigation } from './hooks/useNavigation';
import { useShotEditing } from './hooks/useShotEditing';
import { useCast } from './hooks/useCast';
import { useAgentBridge } from './hooks/useAgentBridge';

// 页面装配：按原顺序调用各功能 hook（顺序即 Hooks 调用顺序，请勿调整），再渲染。
// 各功能的状态与处理函数见 src/hooks/。
export default function App() {
  let ctx = useStudioState();
  ctx = { ...ctx, ...useProjectPersistence(ctx) };
  ctx = { ...ctx, ...useStoryboard(ctx) };
  ctx = { ...ctx, ...useHealth(ctx) };
  ctx = { ...ctx, ...useJobPolling(ctx) };
  ctx = { ...ctx, ...useAppInit(ctx) };
  ctx = { ...ctx, ...useAudioProduction(ctx) };
  ctx = { ...ctx, ...usePromptCompile(ctx) };
  ctx = { ...ctx, ...useShotProduction(ctx) };
  ctx = { ...ctx, ...useCompose(ctx) };
  ctx = { ...ctx, ...useNavigation(ctx) };
  ctx = { ...ctx, ...useShotEditing(ctx) };
  ctx = { ...ctx, ...useCast(ctx) };
  ctx = { ...ctx, ...useAgentBridge(ctx) };
  const {
    activeStep,
    activeView,
    actors,
    addShot,
    agentOpen,
    agentRequest,
    aiShotCount,
    aiTargetDuration,
    aspect,
    aspectValue,
    assetModalOpen,
    audioFiles,
    autoAlignTts,
    autoRandomize,
    batchRunning,
    bgmBpm,
    bgmDuration,
    bgmFilename,
    bgmTags,
    bgmVolume,
    bindingVoiceKey,
    burnSubtitles,
    cloudKeepAudio,
    cloudVideoModel,
    compileShots,
    compilingUids,
    composeState,
    composing,
    createBlankProject,
    customChips,
    deleteShot,
    dialogueMode,
    drawerOpen,
    duplicateShot,
    fetchAssets,
    fetchLists,
    generatingBgm,
    generatingNarration,
    generatingStoryboard,
    generatingTts,
    gpuProgress,
    handleAgentJobStarted,
    handleAgentProjectUpdated,
    handleBindRefVoice,
    handleClearRefVoice,
    handleCompose,
    handleGenerateBgm,
    handleGenerateNarration,
    handleGenerateStoryboard,
    handleGenerateTts,
    handleGenerateVideoSingle,
    handlePlayComposition,
    handleProduceAll,
    handleRemoveRefImage,
    handleRenameRefImage,
    handleRerollShot,
    handleSuggestBgmTags,
    handleUploadAudio,
    handleUploadRefImage,
    handleUploadShotImage,
    health,
    historyComps,
    historyProjects,
    homeCreationMode,
    homeVisualStyle,
    imageEngine,
    keepVideoAudio,
    lightboxSrc,
    manualDialogueRef,
    manualEngineRef,
    manualTransitionRef,
    manualVideoProvRef,
    mode,
    moveShotDown,
    moveShotUp,
    narrationStyle,
    navigateHome,
    navigateStep,
    negativePrompt,
    openProjectById,
    pollComposeJob,
    prefix,
    projectId,
    pushToast,
    refImages,
    refreshHealth,
    renderShotFooter,
    saveProjectNow,
    saveState,
    scheduleSave,
    seed,
    setAgentOpen,
    setAgentRequest,
    setAiShotCount,
    setAiTargetDuration,
    setAspectValue,
    setAssetModalOpen,
    setAutoAlignTts,
    setAutoRandomize,
    setBgmBpm,
    setBgmDuration,
    setBgmFilename,
    setBgmTags,
    setBgmVolume,
    setBurnSubtitles,
    setCloudKeepAudio,
    setCloudVideoModel,
    setComposeState,
    setCustomChips,
    setDialogueMode,
    setDrawerOpen,
    setHomeCreationMode,
    setHomeVisualStyle,
    setImageEngine,
    setKeepVideoAudio,
    setLightboxSrc,
    setMode,
    setNarrationStyle,
    setNegativePrompt,
    setPrefix,
    setProjectId,
    setSeed,
    setStoryIdea,
    setStoryPlanMode,
    setTitle,
    setTransitionType,
    setTtsVoice,
    setVideoProvider,
    setViewMode,
    sfxList,
    shots,
    storyIdea,
    storyPlanMode,
    suggestingBgm,
    title,
    toggleActorInProject,
    toggleShotUseVideo,
    transitionType,
    ttsBusyUid,
    ttsVoice,
    updateAllNarrations,
    updateShotDialogue,
    updateShotDuration,
    updateShotMotion,
    updateShotNarration,
    updateShotPrompt,
    updateShotSceneZh,
    updateShotVideoPrompt,
    videoProvider,
    viewMode,
  } = ctx;

  const readyCount = shots.filter((s) => Boolean(s.filename || s.videoFilename)).length;

  const ttsCount = shots.filter((s) => Boolean(s.ttsFilename)).length;

  const nativeSpeech = isH3NativeSpeech(mode, videoProvider);

  // 已有声音的镜头数（TTS 旁白 + H3 角色原声）
  const voicedCount = shots.filter((s) => isVoiced(s, nativeSpeech)).length;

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
