// 一句话创意生成分镜剧本
import { useCallback } from 'react';
import { DEFAULT_NEGATIVE_PROMPT, HOME_STYLE_OPTIONS, MAX_SHOT_COUNT, MAX_TARGET_DURATION, MIN_SHOT_COUNT, MIN_TARGET_DURATION, MOTION_CYCLE, STYLE_CHIPS } from '../data/presets';
import { buildStudioPath, pushBrowserPath } from '../lib/appRoute';

export function useStoryboard(ctx) {
  const {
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
    setActiveStep,
    setActiveView,
    setAiShotCount,
    setAiTargetDuration,
    setComposeState,
    setDialogueMode,
    setGeneratingStoryboard,
    setMode,
    setNegativePrompt,
    setPrefix,
    setProjectId,
    setRefImages,
    setShots,
    setTitle,
    stateRef,
    storyIdea,
    storyPlanMode,
  } = ctx;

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
  }, [aiShotCount, aiTargetDuration, buildShot, dialogueMode, fetchLists, homeCreationMode, homeVisualStyle, mode, narrationStyle, pushToast, saveProjectNow, setActiveStep, setActiveView, setAiShotCount, setAiTargetDuration, setComposeState, setDialogueMode, setGeneratingStoryboard, setMode, setNegativePrompt, setPrefix, setProjectId, setRefImages, setShots, setTitle, stateRef, storyIdea, storyPlanMode]);

  return {
    handleGenerateStoryboard,
  };
}
