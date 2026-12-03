// 分镜字段编辑、增删、排序、复制
import { MOTION_CYCLE } from '../data/presets';

export function useShotEditing(ctx) {
  const {
    buildShot,
    dialogueMode,
    mode,
    scheduleSave,
    setShots,
  } = ctx;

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

  return {
    updateShotPrompt,
    updateShotVideoPrompt,
    updateShotDialogue,
    updateShotSceneZh,
    updateShotNarration,
    updateAllNarrations,
    updateShotMotion,
    updateShotDuration,
    moveShotUp,
    moveShotDown,
    duplicateShot,
    deleteShot,
    addShot,
  };
}
