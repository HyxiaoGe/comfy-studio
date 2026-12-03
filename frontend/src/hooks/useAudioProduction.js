// 旁白、配音（TTS）、上传音频、AI 配乐
import { hasNativeVoice, isH3NativeSpeech } from '../data/tts';
import { randomSeed } from '../lib/appRoute';

export function useAudioProduction(ctx) {
  const {
    bgmBpm,
    bgmDuration,
    bgmTags,
    bgmTimerRef,
    fetchLists,
    mode,
    narrationStyle,
    prefix,
    projectId,
    pushToast,
    refreshHealth,
    saveProjectNow,
    setBgmBpm,
    setBgmFilename,
    setBgmTags,
    setGeneratingBgm,
    setGeneratingNarration,
    setGeneratingTts,
    setShots,
    setSuggestingBgm,
    setTtsBusyUid,
    shots,
    stateRef,
    title,
    ttsVoice,
    videoProvider,
  } = ctx;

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

  return {
    handleGenerateNarration,
    handleGenerateTts,
    handleUploadAudio,
    handleSuggestBgmTags,
    handleGenerateBgm,
  };
}
