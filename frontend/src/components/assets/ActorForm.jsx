// 新建 / 编辑演员：AI 定妆照与音色、从影视片段提取、上传图片与音频
import { useEffect, useRef, useState } from 'react';
import { useToast } from '../ui/ToastProvider';
import { DRAFT_KEY, EMPTY_FORM, clearDraft, formFromTemplate, isNonAiActor } from './actorFormData';
import { extractFromMedia, fileToDataUrl, postJson, readJson, stageMedia } from './assetApi';
import { useAudioPreview } from './useAudioPreview';
import ActorFormHeader from './actor/ActorFormHeader';
import TemplatePicker from './actor/TemplatePicker';
import AiMediaSource from './actor/AiMediaSource';
import VideoMediaSource from './actor/VideoMediaSource';
import UploadMediaSource from './actor/UploadMediaSource';
import ActorProfileFields from './actor/ActorProfileFields';
import ActorFormFooter from './actor/ActorFormFooter';

export function ActorForm({
  initial,
  onCancel,
  onSaved,
  aiAvailable = false,
  genres = [],
  roleTypes = [],
  artStyles = [],
  defaultArtStyle = 'bjd3d',
  templates = [],
  usedTemplates = new Set(),
  nav = null,
  sfxList = [],
}) {
  const { pushToast } = useToast();
  const [form, setForm] = useState({ ...EMPTY_FORM, ...(initial || {}), artStyle: initial?.artStyle || defaultArtStyle });
  // 打开表单时的内容快照：只有真的改过才算「未保存」，只是点进来看看不弹确认、不存草稿
  const snapshot = (f) => {
    const { imageBase64, imageUrl, audioUrl, _k, ...rest } = f || {};
    return JSON.stringify({ ...rest, img64: Boolean(imageBase64) });
  };
  const baselineRef = useRef(snapshot(form));
  const isChanged = () => snapshot(form) !== baselineRef.current;
  const nonAi = isNonAiActor(initial);
  const [source, setSource] = useState(nonAi ? 'upload' : aiAvailable ? 'ai' : 'video'); // ai | video | upload
  const [showMedia, setShowMedia] = useState(!nonAi);
  const [candidates, setCandidates] = useState([]);
  const [recent, setRecent] = useState([]);
  const [recentVoices, setRecentVoices] = useState([]);
  const [showAllRecent, setShowAllRecent] = useState(false);
  const [editPrompt, setEditPrompt] = useState('');
  const { playingKey: playingVoice, toggle: toggleVoice } = useAudioPreview();

  // 最近生成的候选默认只看「同一个角色模板」下的（空白新建 = 无模板），避免不同角色的图混在一起
  const recentQuery = () =>
    `template_id=${encodeURIComponent(form.templateId || '')}&actor_id=${encodeURIComponent(form.id || '')}${
      showAllRecent ? '&all=1' : ''
    }`;
  const loadRecent = () => {
    const q = recentQuery();
    fetch(`/api/actors/portrait-candidates?${q}`)
      .then((r) => (r.ok ? r.json() : null))
      .then((d) => d && setRecent(d.candidates || []))
      .catch(() => {});
    fetch(`/api/actors/voice-candidates?${q}`)
      .then((r) => (r.ok ? r.json() : null))
      .then((d) => d && setRecentVoices(d.candidates || []))
      .catch(() => {});
  };

  useEffect(() => {
    loadRecent();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [form.templateId, showAllRecent]);

  // 空格键：播放 / 暂停已绑定的原声（在输入框、下拉框、按钮上按空格保持原有行为）
  useEffect(() => {
    const onKey = (e) => {
      if (e.code !== 'Space' && e.key !== ' ') return;
      const el = e.target;
      const tag = (el?.tagName || '').toLowerCase();
      if (['input', 'textarea', 'select', 'button'].includes(tag) || el?.isContentEditable) return;
      const sfxItem = sfxList.find((x) => x.id === form.signatureSfxId);
      if (form.audioUrl && form.audioFilename) {
        e.preventDefault();
        toggleVoice(form.audioFilename, form.audioUrl);
      } else if (sfxItem?.url) {
        e.preventDefault();
        toggleVoice(`sfx:${sfxItem.id}`, sfxItem.url);
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [form.audioUrl, form.audioFilename, form.signatureSfxId, sfxList, toggleVoice]);

  // 从演员卡片进入编辑时，自动试听一遍已绑定的原声（只播一次；被浏览器拦截则静默跳过）
  useEffect(() => {
    if (initial?.id && initial?.audioUrl && initial?.audioFilename) {
      toggleVoice(initial.audioFilename, initial.audioUrl);
    } else if (initial?.id && initial?.signatureSfxId) {
      // 不开口的角色（如叮叮叔）自动试听他的标志音效
      const sfxItem = sfxList.find((x) => x.id === initial.signatureSfxId);
      if (sfxItem?.url) toggleVoice(`sfx:${sfxItem.id}`, sfxItem.url);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // 表单草稿自动保存：刷新页面后可以继续，不丢已经填好的内容和已选的候选图
  useEffect(() => {
    try {
      const { imageBase64, ...rest } = form;
      if (snapshot(form) !== baselineRef.current) {
        localStorage.setItem(DRAFT_KEY, JSON.stringify({ ...rest, imageUrl: imageBase64 ? '' : rest.imageUrl }));
      }
    } catch {
      // ignore quota errors
    }
  }, [form]);
  const [staged, setStaged] = useState(null);
  const [busy, setBusy] = useState('');
  const [dragOver, setDragOver] = useState(false);
  const [audioStart, setAudioStart] = useState(0);
  const [audioDur, setAudioDur] = useState(10);
  const [denoise, setDenoise] = useState(true);
  const videoRef = useRef(null);
  const imgInputRef = useRef(null);
  const audInputRef = useRef(null);
  const vidInputRef = useRef(null);

  const patch = (p) => setForm((prev) => ({ ...prev, ...p }));

  const handleStageVideo = async (file) => {
    if (!file) return;
    if (file.size > 150 * 1024 * 1024) {
      pushToast('源视频最大支持 150MB', 'error');
      return;
    }
    setBusy('stage');
    try {
      const st = await stageMedia(file);
      setStaged(st);
      setAudioStart(0);
      pushToast(`已载入片段（${st.duration}s${st.hasAudio ? '' : '，无音轨'}）`, 'success');
    } catch (e) {
      pushToast(`上传源视频失败：${e.message}`, 'error');
    } finally {
      setBusy('');
    }
  };

  const handleCaptureFrame = async () => {
    if (!staged) return;
    const sec = videoRef.current ? videoRef.current.currentTime : 0;
    setBusy('frame');
    try {
      const res = await extractFromMedia({
        staged_filename: staged.stagedFilename,
        extract_frame: true,
        frame_sec: sec,
      });
      patch({ imageFilename: res.imageFilename, imageUrl: res.imageUrl, imageBase64: '' });
      pushToast(`已截取第 ${sec.toFixed(1)}s 画面作为定妆照`, 'success');
    } catch (e) {
      pushToast(`截帧失败：${e.message}`, 'error');
    } finally {
      setBusy('');
    }
  };

  const handleExtractVoice = async (stagedFilename) => {
    const fn = stagedFilename || staged?.stagedFilename;
    if (!fn) return;
    setBusy('voice');
    try {
      const res = await extractFromMedia({
        staged_filename: fn,
        extract_audio: true,
        audio_start_sec: Math.max(0, Number(audioStart) || 0),
        audio_duration_sec: Math.max(3, Math.min(25, Number(audioDur) || 10)),
        denoise,
      });
      patch({ audioFilename: res.audioFilename, audioUrl: res.audioUrl, audioDuration: res.audioDuration });
      pushToast(`已提取 ${res.audioDuration}s 降噪原声`, 'success');
    } catch (e) {
      pushToast(`提取原声失败：${e.message}`, 'error');
    } finally {
      setBusy('');
    }
  };

  const handleUploadImage = async (file) => {
    if (!file) return;
    try {
      const dataUrl = await fileToDataUrl(file);
      patch({ imageBase64: dataUrl, imageUrl: dataUrl, imageFilename: '' });
    } catch (e) {
      pushToast(e.message, 'error');
    }
  };

  const handleUploadAudio = async (file) => {
    if (!file) return;
    setBusy('voice');
    try {
      const st = await stageMedia(file);
      setBusy('');
      await handleExtractVoice(st.stagedFilename);
    } catch (e) {
      pushToast(`上传音频失败：${e.message}`, 'error');
      setBusy('');
    }
  };

  const handleGeneratePortraits = async (mode = 'create') => {
    const prompt = mode === 'edit' ? editPrompt.trim() : (form.appearance || '').trim();
    if (!prompt) {
      pushToast(mode === 'edit' ? '请写清楚要换成什么造型' : '请先填写外貌描述', 'error');
      return;
    }
    setBusy(mode === 'edit' ? 'edit' : 'portrait');
    try {
      const res = await postJson('/api/actors/generate-portraits', {
        mode,
        prompt,
        style: form.artStyle || defaultArtStyle,
        template_id: form.templateId || '',
        actor_id: form.id || '',
        n: 4,
        ref_image_filename: mode === 'edit' ? form.imageFilename : undefined,
      });
      setCandidates(res.candidates || []);
      loadRecent();
      pushToast(
        `已用 ${res.model || '百炼'} 生成 ${res.candidates?.length || 0} 张候选，点一张选为定妆照（7 天内都能在「最近生成」里找回）`,
        'success'
      );
    } catch (e) {
      pushToast(`生成失败：${e.message}`, 'error');
    } finally {
      setBusy('');
    }
  };

  const handleDesignVoice = async () => {
    if (!(form.voicePrompt || '').trim()) {
      pushToast('请先填写声音描述', 'error');
      return;
    }
    const line = (form.sampleLine || '').trim();
    if (line.length < 15 || line.length > 200) {
      pushToast('试音台词需要 15~200 个字（建议 40~60 字，约 10 秒）', 'error');
      return;
    }
    setBusy('voice');
    try {
      const res = await postJson('/api/actors/design-voice', {
        voice_prompt: form.voicePrompt.trim(),
        preview_text: line,
        template_id: form.templateId || '',
        actor_id: form.id || '',
      });
      patch({
        audioFilename: res.audioFilename,
        audioUrl: res.audioUrl,
        audioDuration: res.audioDuration,
        voiceId: res.voiceId,
      });
      loadRecent();
      pushToast(`已生成原创音色（${res.audioDuration}s），试听满意就保存（7 天内可在「最近设计的音色」里找回）`, 'success');
    } catch (e) {
      pushToast(`音色设计失败：${e.message}`, 'error');
    } finally {
      setBusy('');
    }
  };

  const handleSave = async () => {
    if (!form.name.trim()) {
      pushToast('请填写演员名字', 'error');
      return;
    }
    if (!form.imageFilename && !form.imageBase64) {
      pushToast('请先截取或上传一张定妆照', 'error');
      return;
    }
    setBusy('save');
    try {
      const body = {
        id: form.id || undefined,
        name: form.name.trim(),
        persona: form.persona.trim(),
        audio_filename: form.audioFilename || '',
        genre: form.genre || '',
        role_type: form.roleType || '',
        gender: form.gender || '',
        age_group: form.ageGroup || '',
        appearance: form.appearance || '',
        voice_prompt: form.voicePrompt || '',
        voice_id: form.voiceId || '',
        template_id: form.templateId || '',
        art_style: form.artStyle || '',
        signature_sfx_id: form.signatureSfxId || '',
      };
      if (form.imageBase64) body.image_base64 = form.imageBase64;
      else body.image_filename = form.imageFilename;
      const r = await fetch('/api/actors', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(body),
      });
      const data = await readJson(r);
      clearDraft();
      pushToast(`已保存演员「${data.actor.name}」`, 'success');
      onSaved?.(data.actor);
    } catch (e) {
      pushToast(`保存失败：${e.message}`, 'error');
    } finally {
      setBusy('');
    }
  };

  const currentTemplate = templates.find((t) => t.id === form.templateId) || null;
  const isDirty = () => {
    if (!isChanged()) return false;
    if (form.imageFilename || form.audioFilename || form.imageBase64) return true;
    if (currentTemplate) {
      return (
        form.appearance !== currentTemplate.appearance ||
        form.persona !== currentTemplate.persona ||
        form.name !== currentTemplate.default_name
      );
    }
    return Boolean(form.name || form.appearance || form.persona || form.voicePrompt);
  };

  const switchTemplate = (t) => {
    if ((t?.id || '') === (form.templateId || '')) return;
    if (isDirty() && !window.confirm('换成另一个模板会替换当前填写的内容。已经生成的图和音色 7 天内仍能在「最近生成」里找回，确定切换吗？'))
      return;
    setForm(t ? { ...formFromTemplate(t), artStyle: form.artStyle } : { ...EMPTY_FORM, artStyle: form.artStyle });
    setCandidates([]);
    setEditPrompt('');
  };

  const handleBack = () => {
    if (
      isChanged() &&
      !window.confirm(
        form.id
          ? `放弃对「${form.name || '这个演员'}」的修改？`
          : '放弃这个未保存的演员？（生成过的候选图和音色 7 天内仍可在「最近生成」里找回）'
      )
    )
      return;
    clearDraft();
    onCancel?.();
  };

  const goTo = (fn) => {
    if (!fn) return;
    if (isChanged() && !window.confirm(`切换到另一个演员会放弃对「${form.name || '当前演员'}」的修改，确定吗？`)) return;
    clearDraft();
    fn();
  };

  // ← → 切换上一个 / 下一个演员（在输入框、下拉框里保持原有行为）
  useEffect(() => {
    if (!nav) return undefined;
    const onKey = (e) => {
      if (e.key !== 'ArrowLeft' && e.key !== 'ArrowRight') return;
      const el = e.target;
      const tag = (el?.tagName || '').toLowerCase();
      if (['input', 'textarea', 'select'].includes(tag) || el?.isContentEditable) return;
      e.preventDefault();
      goTo(e.key === 'ArrowLeft' ? nav.onPrev : nav.onNext);
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  });

  const inputCls =
    'w-full rounded-lg border border-slate-700/80 bg-[#090d14] px-2.5 py-1.5 text-xs text-slate-100 placeholder:text-slate-500 focus:outline-none focus:border-blue-500';

  const templateGenres = genres.filter((g) => templates.some((t) => t.genre === g));

  return (
    <div className="rounded-xl border border-blue-500/30 bg-[#0c121e] p-3 space-y-3">
      <ActorFormHeader
        aiAvailable={aiAvailable}
        form={form}
        goTo={goTo}
        handleBack={handleBack}
        nav={nav}
        nonAi={nonAi}
        setSource={setSource}
        showMedia={showMedia}
        source={source}
      />

      <TemplatePicker
        currentTemplate={currentTemplate}
        form={form}
        switchTemplate={switchTemplate}
        templateGenres={templateGenres}
        templates={templates}
        usedTemplates={usedTemplates}
      />

      {showMedia ? (
        <>
      {source === 'ai' ? (
        <AiMediaSource
          artStyles={artStyles}
          busy={busy}
          candidates={candidates}
          defaultArtStyle={defaultArtStyle}
          editPrompt={editPrompt}
          form={form}
          handleDesignVoice={handleDesignVoice}
          handleGeneratePortraits={handleGeneratePortraits}
          inputCls={inputCls}
          patch={patch}
          playingVoice={playingVoice}
          recent={recent}
          recentVoices={recentVoices}
          setEditPrompt={setEditPrompt}
          setShowAllRecent={setShowAllRecent}
          showAllRecent={showAllRecent}
          toggleVoice={toggleVoice}
        />
      ) : source === 'video' ? (
        <VideoMediaSource
          audioDur={audioDur}
          audioStart={audioStart}
          busy={busy}
          denoise={denoise}
          dragOver={dragOver}
          handleCaptureFrame={handleCaptureFrame}
          handleExtractVoice={handleExtractVoice}
          handleStageVideo={handleStageVideo}
          setAudioDur={setAudioDur}
          setAudioStart={setAudioStart}
          setDenoise={setDenoise}
          setDragOver={setDragOver}
          setStaged={setStaged}
          staged={staged}
          vidInputRef={vidInputRef}
          videoRef={videoRef}
        />
      ) : (
        <UploadMediaSource
          audInputRef={audInputRef}
          audioDur={audioDur}
          audioStart={audioStart}
          busy={busy}
          handleUploadAudio={handleUploadAudio}
          handleUploadImage={handleUploadImage}
          imgInputRef={imgInputRef}
          setAudioStart={setAudioStart}
        />
      )}
        </>
      ) : null}

      <ActorProfileFields
        form={form}
        genres={genres}
        inputCls={inputCls}
        patch={patch}
        playingVoice={playingVoice}
        roleTypes={roleTypes}
        sfxList={sfxList}
        toggleVoice={toggleVoice}
      />

      <ActorFormFooter
        busy={busy}
        handleBack={handleBack}
        handleSave={handleSave}
        nonAi={nonAi}
        setShowMedia={setShowMedia}
        showMedia={showMedia}
      />
    </div>
  );
}
