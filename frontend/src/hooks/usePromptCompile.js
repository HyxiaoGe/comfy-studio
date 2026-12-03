// 中文分镜 → 英文提示词编译（生成前自动同步）
import { useCallback } from 'react';

export function usePromptCompile(ctx) {
  const {
    health,
    pushToast,
    scheduleSave,
    setCompilingUids,
    setShots,
    stateRef,
  } = ctx;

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
  }, [setShots, stateRef]);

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

  return {
    effectiveDialogueMode,
    applyCompiledShots,
    compileShots,
    ensureCompiledForImages,
  };
}
