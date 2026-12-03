// 角色参考图、绑定原声、从演员库选角


export function useCast(ctx) {
  const {
    dialogueMode,
    health,
    manualDialogueRef,
    manualEngineRef,
    manualVideoProvRef,
    mode,
    pushToast,
    refImages,
    saveProjectNow,
    scheduleSave,
    setBindingVoiceKey,
    setDialogueMode,
    setImageEngine,
    setRefImages,
    setVideoProvider,
    stateRef,
  } = ctx;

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

  return {
    handleUploadRefImage,
    handleRenameRefImage,
    handleRemoveRefImage,
    handleBindRefVoice,
    toggleActorInProject,
    handleClearRefVoice,
  };
}
