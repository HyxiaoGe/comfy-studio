import { useEffect, useRef, useState } from 'react';
import {
  Camera,
  Check,
  Drama,
  Film,
  Loader2,
  Mic,
  Music,
  Play,
  Plus,
  Square,
  Trash2,
  Upload,
  Wand2,
  UserMinus,
  UserPlus,
  Users,
  X,
} from 'lucide-react';
import { useToast } from './ui/ToastProvider';
import AutoGrowTextarea from './ui/AutoGrowTextarea';

const EMPTY_FORM = {
  id: '',
  name: '',
  persona: '',
  imageFilename: '',
  imageUrl: '',
  imageBase64: '',
  audioFilename: '',
  audioUrl: '',
  audioDuration: 0,
  genre: '',
  roleType: '',
  gender: '',
  ageGroup: '',
  appearance: '',
  voicePrompt: '',
  voiceId: '',
  templateId: '',
  sampleLine: '',
  artStyle: '',
  imageSource: '',
  signatureSfxId: '',
};

export function formFromTemplate(t) {
  return {
    ...EMPTY_FORM,
    name: t.default_name || t.label,
    persona: t.persona || '',
    genre: t.genre || '',
    roleType: t.role_type || '',
    gender: t.gender || '',
    ageGroup: t.age_group || '',
    appearance: t.appearance || '',
    voicePrompt: t.voice_prompt || '',
    sampleLine: t.sample_line || '',
    templateId: t.id || '',
  };
}

export function actorToForm(a) {
  return {
    ...EMPTY_FORM,
    id: a.id,
    name: a.name,
    persona: a.persona,
    imageFilename: a.imageFilename,
    imageUrl: a.imageUrl,
    audioFilename: a.audioFilename,
    audioUrl: a.audioUrl,
    audioDuration: a.audioDuration,
    genre: a.genre,
    roleType: a.roleType,
    gender: a.gender,
    ageGroup: a.ageGroup,
    appearance: a.appearance,
    voicePrompt: a.voicePrompt,
    voiceId: a.voiceId,
    templateId: a.templateId,
    artStyle: a.artStyle,
    imageSource: a.imageSource,
    signatureSfxId: a.signatureSfxId || '',
  };
}

// 不是 AI 生成的已有演员（影视截帧 / 手动上传，比如美剧同人）：编辑页不显示 AI 生成相关的栏目
function isNonAiActor(f) {
  if (!f?.id) return false;
  const aiMade = String(f.imageSource || '').startsWith('qwen-image') || f.appearance || f.voicePrompt || f.templateId;
  return !aiMade;
}

async function postJson(url, body) {
  const r = await fetch(url, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  });
  return readJson(r);
}

const DRAFT_KEY = 'comfy_studio_actor_draft_v1';

function loadDraft() {
  try {
    const d = JSON.parse(localStorage.getItem(DRAFT_KEY) || 'null');
    return d && typeof d === 'object' ? d : null;
  } catch {
    return null;
  }
}

function clearDraft() {
  try {
    localStorage.removeItem(DRAFT_KEY);
  } catch {
    // ignore
  }
}

const GENDERS = ['男', '女'];
const AGE_GROUPS = ['少年', '青年', '中年', '老年'];

async function readJson(r) {
  const data = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(data.error || `HTTP ${r.status}`);
  return data;
}

async function stageMedia(file) {
  const r = await fetch('/api/actors/stage-media', {
    method: 'POST',
    headers: {
      'Content-Type': 'application/octet-stream',
      'X-Filename': encodeURIComponent(file.name),
    },
    body: file,
  });
  return readJson(r);
}

async function extractFromMedia(payload) {
  const r = await fetch('/api/actors/extract-from-media', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
  return readJson(r);
}

function fileToDataUrl(file) {
  return new Promise((resolve, reject) => {
    const fr = new FileReader();
    fr.onload = () => resolve(fr.result);
    fr.onerror = () => reject(new Error('读取图片失败'));
    fr.readAsDataURL(file);
  });
}

function useAudioPreview() {
  const audioRef = useRef(null);
  const [playingKey, setPlayingKey] = useState('');
  useEffect(
    () => () => {
      if (audioRef.current) audioRef.current.pause();
    },
    []
  );
  const toggle = (key, url) => {
    if (!url) return;
    if (playingKey === key && audioRef.current) {
      audioRef.current.pause();
      setPlayingKey('');
      return;
    }
    if (audioRef.current) audioRef.current.pause();
    const a = new Audio(url);
    audioRef.current = a;
    a.onended = () => setPlayingKey('');
    a.onerror = () => setPlayingKey('');
    a.play()
      .then(() => setPlayingKey(key))
      .catch(() => setPlayingKey(''));
  };
  return { playingKey, toggle };
}

function ActorForm({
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
      <div className="flex items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={handleBack}
            className="rounded-lg border border-slate-700 bg-[#111827] hover:bg-slate-800 px-2 py-1 text-[11px] text-slate-300 cursor-pointer"
          >
            ← 返回演员库
          </button>
          <span className="text-xs font-semibold text-slate-100">{form.id ? `编辑：${form.name || '演员'}` : '新建演员'}</span>
          {nav && nav.total > 1 ? (
            <div className="flex items-center gap-1 text-[11px] text-slate-400">
              <button
                type="button"
                title="上一个演员（←）"
                onClick={() => goTo(nav.onPrev)}
                className="rounded-md border border-slate-700 bg-[#111827] hover:bg-slate-800 px-1.5 py-0.5 text-slate-200 cursor-pointer"
              >
                ‹
              </button>
              <span className="tabular-nums">
                {nav.index + 1}/{nav.total}
              </span>
              <button
                type="button"
                title="下一个演员（→）"
                onClick={() => goTo(nav.onNext)}
                className="rounded-md border border-slate-700 bg-[#111827] hover:bg-slate-800 px-1.5 py-0.5 text-slate-200 cursor-pointer"
              >
                ›
              </button>
            </div>
          ) : null}
        </div>
        {showMedia ? (
        <div className="flex items-center gap-2">
          <span className="text-[10.5px] text-slate-500">素材来源</span>
          <div role="tablist" className="flex items-center gap-3 border-b border-slate-800">
          {[
            ...(aiAvailable && !nonAi ? [{ v: 'ai', label: 'AI 生成（推荐）', Icon: Wand2 }] : []),
            { v: 'video', label: '从影视片段提取', Icon: Film },
            { v: 'upload', label: '上传图片 + 音频', Icon: Upload },
          ].map(({ v, label, Icon }) => (
            <button
              key={v}
              type="button"
              role="tab"
              aria-selected={source === v}
              onClick={() => setSource(v)}
              className={`-mb-px inline-flex items-center gap-1 border-b-2 px-0.5 pb-1 text-[11px] cursor-pointer ${
                source === v
                  ? 'border-blue-400 text-blue-200'
                  : 'border-transparent text-slate-500 hover:text-slate-300'
              }`}
            >
              <Icon className="w-3 h-3" />
              <span>{label}</span>
            </button>
          ))}
          </div>
        </div>
        ) : null}
      </div>

      {!form.id && templates.length ? (
        <div className="space-y-1.5 rounded-lg border border-slate-800 bg-[#090d14] p-2">
          <div className="flex items-center gap-1.5 flex-wrap">
            <span className="text-[10.5px] text-slate-500 w-9 shrink-0">模板</span>
            <button
              type="button"
              onClick={() => switchTemplate(null)}
              className={`rounded-full px-2.5 py-0.5 text-[11px] border cursor-pointer ${
                !form.templateId
                  ? 'border-blue-400/60 bg-blue-500/20 text-blue-100'
                  : 'border-slate-700 text-slate-400 hover:text-slate-200'
              }`}
            >
              空白
            </button>
          </div>
          {templateGenres.map((g) => (
            <div key={g} className="flex items-center gap-1.5 flex-wrap">
              <span className="text-[10.5px] text-slate-500 w-9 shrink-0">{g}</span>
              {templates
                .filter((t) => t.genre === g)
                .map((t) => {
                  const active = form.templateId === t.id;
                  return (
                    <button
                      key={t.id}
                      type="button"
                      title={`${t.role_type} · ${t.persona}`}
                      onClick={() => switchTemplate(t)}
                      className={`rounded-full px-2.5 py-0.5 text-[11px] border cursor-pointer ${
                        active
                          ? 'border-amber-400/70 bg-amber-500/20 text-amber-100'
                          : 'border-slate-700 text-slate-300 hover:border-amber-400/40'
                      }`}
                    >
                      {t.label}
                      {usedTemplates.has(t.id) ? <span className="ml-1 text-emerald-400">✓</span> : null}
                    </button>
                  );
                })}
            </div>
          ))}
          {currentTemplate ? (
            <p className="text-[10.5px] text-slate-500 leading-relaxed">
              {currentTemplate.role_type} · {currentTemplate.persona}
            </p>
          ) : null}
        </div>
      ) : null}

      {showMedia ? (
        <>
      {source === 'ai' ? (
        <div className="space-y-3">
          <div className="space-y-1.5">
            <span className="text-[11px] font-medium text-cyan-200">外貌描述（AI 生成定妆照）</span>
            <AutoGrowTextarea
              minHeight={52}
              value={form.appearance}
              onChange={(e) => patch({ appearance: e.target.value })}
              placeholder="少写细节、多写特征：年龄、发型发色、一两个五官特点、服装、神态（画风和构图会自动补上）"
              className={`${inputCls} leading-relaxed`}
            />
            <div className="flex flex-wrap items-center gap-2">
              {artStyles.length ? (
                <select
                  value={form.artStyle || defaultArtStyle}
                  onChange={(e) => patch({ artStyle: e.target.value })}
                  title="同一部剧的角色请保持同一画风"
                  className="rounded-lg border border-slate-700/80 bg-[#090d14] px-2 py-1.5 text-[11px] text-slate-200 focus:outline-none focus:border-blue-500"
                >
                  {artStyles.map((o) => (
                    <option key={o.value} value={o.value}>
                      画风：{o.label}
                    </option>
                  ))}
                </select>
              ) : null}
              <button
                type="button"
                disabled={Boolean(busy)}
                onClick={() => handleGeneratePortraits('create')}
                className="inline-flex items-center gap-1 rounded-lg border border-cyan-500/40 bg-cyan-500/15 hover:bg-cyan-500/25 disabled:opacity-45 px-2.5 py-1.5 text-[11px] font-medium text-cyan-100 cursor-pointer"
              >
                {busy === 'portrait' ? <Loader2 className="w-3 h-3 animate-spin" /> : <Wand2 className="w-3 h-3" />}
                <span>{busy === 'portrait' ? '生成中（约 20~40 秒）…' : '生成 4 张候选'}</span>
              </button>
              {form.imageFilename ? (
                <>
                  <input
                    type="text"
                    value={editPrompt}
                    onChange={(e) => setEditPrompt(e.target.value)}
                    placeholder="换造型：如「换成古装红色嫁衣，头戴凤冠」"
                    className="flex-1 min-w-[180px] rounded-lg border border-slate-700/80 bg-[#090d14] px-2.5 py-1.5 text-[11px] text-slate-100 placeholder:text-slate-500 focus:outline-none focus:border-blue-500"
                  />
                  <button
                    type="button"
                    disabled={Boolean(busy)}
                    onClick={() => handleGeneratePortraits('edit')}
                    title="保持当前定妆照的脸不变，只改服装、发型或场景"
                    className="inline-flex items-center gap-1 rounded-lg border border-violet-500/40 bg-violet-500/15 hover:bg-violet-500/25 disabled:opacity-45 px-2.5 py-1.5 text-[11px] font-medium text-violet-100 cursor-pointer"
                  >
                    {busy === 'edit' ? <Loader2 className="w-3 h-3 animate-spin" /> : <Wand2 className="w-3 h-3" />}
                    <span>同一张脸换造型</span>
                  </button>
                </>
              ) : null}
            </div>
            {candidates.length ? (
              <div className="grid grid-cols-4 gap-2">
                {candidates.map((c) => {
                  const picked = form.imageFilename === c.filename;
                  return (
                    <button
                      key={c.filename}
                      type="button"
                      onClick={() => patch({ imageFilename: c.filename, imageUrl: c.url, imageBase64: '', imageSource: c.source || '' })}
                      title={c.source ? `由 ${c.source} 生成` : ''}
                      className={`relative aspect-[3/4] rounded-lg overflow-hidden border-2 cursor-pointer ${
                        picked ? 'border-emerald-400' : 'border-transparent hover:border-slate-500'
                      }`}
                    >
                      <img src={c.url} alt="候选" className="w-full h-full object-cover" />
                      {picked ? (
                        <span className="absolute top-1 right-1 rounded-full bg-emerald-500 p-0.5">
                          <Check className="w-3 h-3 text-white" />
                        </span>
                      ) : null}
                    </button>
                  );
                })}
              </div>
            ) : null}
            {!recent.filter((r) => !candidates.some((c) => c.filename === r.filename)).length ? (
              <button
                type="button"
                onClick={() => setShowAllRecent((v) => !v)}
                className="text-[10.5px] text-slate-500 hover:text-slate-300 cursor-pointer"
              >
                {showAllRecent ? '只看本角色的候选' : '这个角色还没有生成过候选 · 看全部角色的候选'}
              </button>
            ) : null}
            {recent.filter((r) => !candidates.some((c) => c.filename === r.filename)).length ? (
              <div className="space-y-1">
                <div className="flex items-center justify-between gap-2">
                  <span className="text-[10.5px] text-slate-500">
                    {showAllRecent ? '最近 7 天生成过的全部候选' : '这个角色最近 7 天生成过的候选'}（点一张直接用，不再花钱）
                  </span>
                  <button
                    type="button"
                    onClick={() => setShowAllRecent((v) => !v)}
                    className="text-[10.5px] text-slate-400 hover:text-slate-200 cursor-pointer shrink-0"
                  >
                    {showAllRecent ? '只看本角色' : '看全部'}
                  </button>
                </div>
                <div className="flex gap-1.5 overflow-x-auto pb-1">
                  {recent
                    .filter((r) => !candidates.some((c) => c.filename === r.filename))
                    .map((c) => {
                      const picked = form.imageFilename === c.filename;
                      return (
                        <button
                          key={c.filename}
                          type="button"
                          title={`由 ${c.source || '未知模型'} 生成${c.used ? '（已被某个演员用作定妆照）' : ''}`}
                          onClick={() => patch({ imageFilename: c.filename, imageUrl: c.url, imageBase64: '', imageSource: c.source || '' })}
                          className={`relative shrink-0 w-16 aspect-[3/4] rounded-md overflow-hidden border-2 cursor-pointer ${
                            picked ? 'border-emerald-400' : 'border-transparent hover:border-slate-500'
                          }`}
                        >
                          <img src={c.url} alt="候选" loading="lazy" className="w-full h-full object-cover" />
                          {c.used ? (
                            <span className="absolute bottom-0 inset-x-0 bg-black/60 text-[9px] text-slate-300 text-center">已用</span>
                          ) : null}
                        </button>
                      );
                    })}
                </div>
              </div>
            ) : null}
          </div>
          <div className="space-y-1.5">
            <span className="text-[11px] font-medium text-emerald-200">声音描述（AI 设计原创音色）</span>
            <AutoGrowTextarea
              minHeight={36}
              value={form.voicePrompt}
              onChange={(e) => patch({ voicePrompt: e.target.value })}
              placeholder="性别、年龄、音调、语速、情绪，如：28岁男性，低沉有磁性，语速偏慢，语气冷峻"
              className={`${inputCls} leading-relaxed`}
            />
            <AutoGrowTextarea
              minHeight={36}
              value={form.sampleLine}
              onChange={(e) => patch({ sampleLine: e.target.value })}
              placeholder="试音台词（15~200 字，建议 40~60 字约 10 秒，会作为 H3 克隆原声的参考样本）"
              className={`${inputCls} leading-relaxed`}
            />
            <button
              type="button"
              disabled={Boolean(busy)}
              onClick={handleDesignVoice}
              className="inline-flex items-center gap-1 rounded-lg border border-emerald-500/40 bg-emerald-500/15 hover:bg-emerald-500/25 disabled:opacity-45 px-2.5 py-1.5 text-[11px] font-medium text-emerald-100 cursor-pointer"
            >
              {busy === 'voice' ? <Loader2 className="w-3 h-3 animate-spin" /> : <Mic className="w-3 h-3" />}
              <span>{busy === 'voice' ? '设计音色中（约 20 秒）…' : form.audioFilename ? '重新设计音色' : '设计音色并试听'}</span>
            </button>
            {recentVoices.length ? (
              <div className="space-y-1">
                <span className="text-[10.5px] text-slate-500">
                  {showAllRecent ? '最近 7 天设计过的全部音色' : '这个角色最近 7 天设计过的音色'}（试听后点「用这个」，不再花钱）
                </span>
                {recentVoices.map((v) => {
                  const picked = form.audioFilename === v.filename;
                  return (
                    <div
                      key={v.filename}
                      className={`flex items-center gap-2 rounded-lg border px-2 py-1.5 ${
                        picked ? 'border-emerald-400/60 bg-emerald-500/10' : 'border-slate-800 bg-[#090d14]'
                      }`}
                    >
                      <button
                        type="button"
                        onClick={() => toggleVoice(v.filename, v.url)}
                        className="rounded-full border border-emerald-500/40 bg-emerald-500/10 p-1 text-emerald-200 cursor-pointer"
                      >
                        {playingVoice === v.filename ? (
                          <Square className="w-2.5 h-2.5 fill-current" />
                        ) : (
                          <Play className="w-2.5 h-2.5 fill-current" />
                        )}
                      </button>
                      <span className="text-[10.5px] text-slate-400 tabular-nums shrink-0">
                        {new Date(v.createdAt * 1000).toLocaleString([], { month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit' })}
                        {' · '}
                        {v.duration}s
                      </span>
                      <span className="flex-1 min-w-0 truncate text-[10.5px] text-slate-500" title={v.voicePrompt || v.previewText}>
                        {v.voicePrompt || v.previewText || '（旧版本未记录描述）'}
                      </span>
                      {v.used ? <span className="text-[10px] text-slate-500 shrink-0">已用</span> : null}
                      <button
                        type="button"
                        disabled={picked}
                        onClick={() =>
                          patch({
                            audioFilename: v.filename,
                            audioUrl: v.url,
                            audioDuration: v.duration,
                            voiceId: v.voiceId || '',
                          })
                        }
                        className="rounded-md border border-slate-700 px-2 py-0.5 text-[10.5px] text-slate-200 hover:bg-slate-800 disabled:opacity-50 cursor-pointer shrink-0"
                      >
                        {picked ? '已选' : '用这个'}
                      </button>
                    </div>
                  );
                })}
              </div>
            ) : null}
          </div>
        </div>
      ) : source === 'video' ? (
        <div className="space-y-2">
          <input
            ref={vidInputRef}
            type="file"
            accept="video/*,.mp4,.mov,.mkv,.webm"
            className="hidden"
            onChange={(e) => {
              handleStageVideo(e.target.files?.[0]);
              e.target.value = '';
            }}
          />
          {staged ? (
            <video
              ref={videoRef}
              src={staged.mediaUrl}
              controls
              preload="auto"
              className="w-full max-h-[260px] rounded-lg bg-black border border-slate-800"
            />
          ) : (
            <button
              type="button"
              onClick={() => vidInputRef.current?.click()}
              onDragOver={(e) => {
                e.preventDefault();
                setDragOver(true);
              }}
              onDragLeave={() => setDragOver(false)}
              onDrop={(e) => {
                e.preventDefault();
                setDragOver(false);
                handleStageVideo(e.dataTransfer.files?.[0]);
              }}
              className={`w-full h-32 rounded-lg border-2 border-dashed flex flex-col items-center justify-center gap-1.5 text-xs cursor-pointer transition-colors ${
                dragOver
                  ? 'border-blue-400 bg-blue-500/10 text-blue-200'
                  : 'border-slate-700 bg-[#090d14] text-slate-400 hover:border-blue-500/60'
              }`}
            >
              {busy === 'stage' ? (
                <Loader2 className="w-5 h-5 animate-spin text-blue-400" />
              ) : (
                <Film className="w-5 h-5 text-blue-400" />
              )}
              <span>{busy === 'stage' ? '正在上传源视频…' : '拖入一段 MP4 / MOV 影视片段（≤150MB），或点击选择'}</span>
            </button>
          )}
          {staged ? (
            <div className="flex flex-wrap items-center gap-2">
              <button
                type="button"
                disabled={Boolean(busy)}
                onClick={handleCaptureFrame}
                className="inline-flex items-center gap-1 rounded-lg border border-cyan-500/40 bg-cyan-500/15 hover:bg-cyan-500/25 disabled:opacity-45 px-2.5 py-1.5 text-[11px] font-medium text-cyan-100 cursor-pointer"
              >
                {busy === 'frame' ? <Loader2 className="w-3 h-3 animate-spin" /> : <Camera className="w-3 h-3" />}
                <span>📸 截取当前画面做头像</span>
              </button>
              <span className="text-[11px] text-slate-400">原声从</span>
              <input
                type="number"
                min={0}
                step={0.1}
                value={audioStart}
                onChange={(e) => setAudioStart(Math.max(0, Number(e.target.value) || 0))}
                className="w-16 rounded border border-slate-700 bg-[#090d14] px-1.5 py-1 text-[11px] tabular-nums text-slate-100"
              />
              <button
                type="button"
                onClick={() => setAudioStart(Number((videoRef.current?.currentTime || 0).toFixed(1)))}
                className="rounded border border-slate-700 bg-[#111827] hover:bg-slate-800 px-1.5 py-1 text-[11px] text-slate-300 cursor-pointer"
              >
                设为起点
              </button>
              <span className="text-[11px] text-slate-400">截取</span>
              <input
                type="number"
                min={3}
                max={25}
                value={audioDur}
                onChange={(e) => setAudioDur(Math.max(3, Math.min(25, Number(e.target.value) || 10)))}
                className="w-12 rounded border border-slate-700 bg-[#090d14] px-1.5 py-1 text-[11px] tabular-nums text-slate-100"
              />
              <span className="text-[11px] text-slate-400">秒</span>
              <label className="inline-flex items-center gap-1 text-[11px] text-slate-400">
                <input type="checkbox" checked={denoise} onChange={(e) => setDenoise(e.target.checked)} />
                降噪
              </label>
              <button
                type="button"
                disabled={Boolean(busy) || !staged.hasAudio}
                onClick={() => handleExtractVoice()}
                title={staged.hasAudio ? '' : '该片段没有音轨'}
                className="inline-flex items-center gap-1 rounded-lg border border-emerald-500/40 bg-emerald-500/15 hover:bg-emerald-500/25 disabled:opacity-45 px-2.5 py-1.5 text-[11px] font-medium text-emerald-100 cursor-pointer"
              >
                {busy === 'voice' ? <Loader2 className="w-3 h-3 animate-spin" /> : <Mic className="w-3 h-3" />}
                <span>🎙️ 降噪提取 {audioDur}s 原声</span>
              </button>
              <button
                type="button"
                onClick={() => setStaged(null)}
                className="ml-auto text-[11px] text-slate-500 hover:text-slate-300 cursor-pointer"
              >
                换一段视频
              </button>
            </div>
          ) : null}
        </div>
      ) : (
        <div className="flex flex-wrap items-center gap-2">
          <input
            ref={imgInputRef}
            type="file"
            accept=".png,.jpg,.jpeg,.webp"
            className="hidden"
            onChange={(e) => {
              handleUploadImage(e.target.files?.[0]);
              e.target.value = '';
            }}
          />
          <input
            ref={audInputRef}
            type="file"
            accept=".wav,.mp3,.m4a,.ogg,.flac,.mp4,.mov"
            className="hidden"
            onChange={(e) => {
              handleUploadAudio(e.target.files?.[0]);
              e.target.value = '';
            }}
          />
          <button
            type="button"
            onClick={() => imgInputRef.current?.click()}
            className="inline-flex items-center gap-1 rounded-lg border border-slate-700 bg-[#111827] hover:bg-slate-800 px-2.5 py-1.5 text-[11px] text-slate-200 cursor-pointer"
          >
            <Upload className="w-3 h-3 text-cyan-400" />
            <span>上传定妆照</span>
          </button>
          <button
            type="button"
            disabled={Boolean(busy)}
            onClick={() => audInputRef.current?.click()}
            className="inline-flex items-center gap-1 rounded-lg border border-slate-700 bg-[#111827] hover:bg-slate-800 disabled:opacity-45 px-2.5 py-1.5 text-[11px] text-slate-200 cursor-pointer"
          >
            {busy === 'voice' ? <Loader2 className="w-3 h-3 animate-spin" /> : <Mic className="w-3 h-3 text-emerald-400" />}
            <span>上传原声（自动截取 {audioDur}s 降噪）</span>
          </button>
          <span className="text-[11px] text-slate-500">从第</span>
          <input
            type="number"
            min={0}
            step={0.5}
            value={audioStart}
            onChange={(e) => setAudioStart(Math.max(0, Number(e.target.value) || 0))}
            className="w-14 rounded border border-slate-700 bg-[#090d14] px-1.5 py-1 text-[11px] tabular-nums text-slate-100"
          />
          <span className="text-[11px] text-slate-500">秒起</span>
        </div>
      )}
        </>
      ) : null}

      <div className="grid grid-cols-[96px_minmax(0,1fr)] gap-3">
        <div className="relative aspect-square rounded-lg border border-slate-800 bg-black overflow-hidden flex items-center justify-center">
          {form.imageUrl ? (
            <img
              src={form.imageUrl}
              alt="定妆照"
              title={form.imageSource ? `定妆照来源：${form.imageSource}` : ''}
              className="w-full h-full object-cover"
            />
          ) : (
            <span className="text-[10px] text-slate-600">待选定妆照</span>
          )}
        </div>
        <div className="space-y-2 min-w-0">
          <input
            type="text"
            value={form.name}
            onChange={(e) => patch({ name: e.target.value })}
            placeholder="角色名字（如：顾景深）"
            className={inputCls}
          />
          <div className="grid grid-cols-4 gap-1.5">
            {[
              ['genre', '题材', genres],
              ['roleType', '定位', roleTypes],
              ['gender', '性别', GENDERS],
              ['ageGroup', '年龄', AGE_GROUPS],
            ].map(([key, label, opts]) => (
              <select
                key={key}
                value={form[key] || ''}
                onChange={(e) => patch({ [key]: e.target.value })}
                className="rounded-lg border border-slate-700/80 bg-[#090d14] px-1.5 py-1.5 text-[11px] text-slate-200 focus:outline-none focus:border-blue-500"
              >
                <option value="">{label}</option>
                {opts.map((o) => (
                  <option key={o} value={o}>
                    {o}
                  </option>
                ))}
              </select>
            ))}
          </div>
          <AutoGrowTextarea
            minHeight={40}
            value={form.persona}
            onChange={(e) => patch({ persona: e.target.value })}
            placeholder="人设与口癖备注（如：暴躁神经质、口头禅 Tight! Tight! Tight!）"
            className={`${inputCls} leading-relaxed`}
          />
          {form.audioUrl ? (
            <div className="flex items-center gap-2 rounded-lg border border-emerald-500/30 bg-emerald-500/10 px-2 py-1.5">
              <Check className="w-3.5 h-3.5 text-emerald-300" />
              <span className="text-[11px] text-emerald-200">已绑定原声</span>
              <span className="text-[11px] text-emerald-300 tabular-nums">{form.audioDuration}s</span>
              <button
                type="button"
                onClick={() => toggleVoice(form.audioFilename, form.audioUrl)}
                className="inline-flex items-center gap-1 rounded-full border border-emerald-500/40 px-2 py-0.5 text-[11px] text-emerald-100 hover:bg-emerald-500/20 cursor-pointer"
              >
                {playingVoice === form.audioFilename ? (
                  <Square className="w-2.5 h-2.5 fill-current" />
                ) : (
                  <Play className="w-2.5 h-2.5 fill-current" />
                )}
                <span>{playingVoice === form.audioFilename ? '停止' : '试听'}</span>
                <span className="text-[10px] text-emerald-300/60">空格</span>
              </button>
              <button
                type="button"
                onClick={() => patch({ audioFilename: '', audioUrl: '', audioDuration: 0, voiceId: '' })}
                className="ml-auto text-[11px] text-slate-500 hover:text-rose-300 cursor-pointer"
              >
                移除
              </button>
            </div>
          ) : (
            <p className="text-[11px] text-slate-500">未绑定原声（不开口的角色可以留空）</p>
          )}
          {sfxList.length ? (
            <div className="flex items-center gap-2">
              <span className="text-[11px] text-slate-400 shrink-0">标志音效</span>
              <select
                value={form.signatureSfxId || ''}
                onChange={(e) => patch({ signatureSfxId: e.target.value })}
                className="min-w-0 flex-1 rounded-lg border border-slate-700/80 bg-[#090d14] px-2 py-1 text-[11px] text-slate-200 focus:outline-none focus:border-blue-500"
              >
                <option value="">无（不关联音效）</option>
                {sfxList.map((x) => (
                  <option key={x.id} value={x.id}>
                    {x.name}
                  </option>
                ))}
              </select>
              {form.signatureSfxId && sfxList.find((x) => x.id === form.signatureSfxId)?.url ? (
                <button
                  type="button"
                  onClick={() => {
                    const x = sfxList.find((y) => y.id === form.signatureSfxId);
                    toggleVoice(`sfx:${x.id}`, x.url);
                  }}
                  className="inline-flex items-center gap-1 rounded-full border border-amber-500/40 px-2 py-0.5 text-[11px] text-amber-100 hover:bg-amber-500/15 cursor-pointer shrink-0"
                >
                  {playingVoice === `sfx:${form.signatureSfxId}` ? (
                    <Square className="w-2.5 h-2.5 fill-current" />
                  ) : (
                    <Play className="w-2.5 h-2.5 fill-current" />
                  )}
                  <span>{playingVoice === `sfx:${form.signatureSfxId}` ? '停止' : '试听'}</span>
                  {!form.audioUrl ? <span className="text-[10px] text-amber-300/60">空格</span> : null}
                </button>
              ) : null}
            </div>
          ) : null}
        </div>
      </div>

      <div className="flex items-center justify-end gap-2">
        {nonAi && !showMedia ? (
          <button
            type="button"
            onClick={() => setShowMedia(true)}
            className="mr-auto text-[11px] text-slate-500 hover:text-slate-300 cursor-pointer"
          >
            更换定妆照或原声
          </button>
        ) : null}
        <button
          type="button"
          onClick={handleBack}
          className="rounded-lg border border-slate-700 bg-[#111827] hover:bg-slate-800 px-3 py-1.5 text-xs text-slate-300 cursor-pointer"
        >
          取消
        </button>
        <button
          type="button"
          disabled={Boolean(busy)}
          onClick={handleSave}
          className="inline-flex items-center gap-1.5 rounded-lg bg-blue-600 hover:bg-blue-500 disabled:opacity-45 px-3 py-1.5 text-xs font-semibold text-white cursor-pointer"
        >
          {busy === 'save' ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Check className="w-3.5 h-3.5" />}
          <span>保存入库</span>
        </button>
      </div>
    </div>
  );
}

function SfxTab({ sfxList, onRefresh }) {
  const { pushToast } = useToast();
  const { playingKey, toggle } = useAudioPreview();
  const [name, setName] = useState('');
  const [busy, setBusy] = useState(false);
  const fileRef = useRef(null);

  const handleUpload = async (file) => {
    if (!file) return;
    setBusy(true);
    try {
      const qs = new URLSearchParams({ name: name.trim() || file.name.replace(/\.[^.]+$/, '') });
      const r = await fetch(`/api/sfx?${qs.toString()}`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/octet-stream', 'X-Filename': encodeURIComponent(file.name) },
        body: file,
      });
      const data = await readJson(r);
      pushToast(`已入库音效「${data.sfx.name}」`, 'success');
      setName('');
      onRefresh?.();
    } catch (e) {
      pushToast(`上传音效失败：${e.message}`, 'error');
    } finally {
      setBusy(false);
    }
  };

  const handleDelete = async (item) => {
    if (!window.confirm(`确定从音效库删除「${item.name}」？`)) return;
    const r = await fetch(`/api/sfx/${encodeURIComponent(item.id)}`, { method: 'DELETE' });
    if (r.ok) {
      pushToast('已删除音效', 'info');
      onRefresh?.();
    }
  };

  return (
    <div className="space-y-3">
      <div className="flex items-center gap-2">
        <input
          ref={fileRef}
          type="file"
          accept=".wav,.mp3,.m4a,.ogg,.flac"
          className="hidden"
          onChange={(e) => {
            handleUpload(e.target.files?.[0]);
            e.target.value = '';
          }}
        />
        <input
          type="text"
          value={name}
          onChange={(e) => setName(e.target.value)}
          placeholder="新音效名称（可选，如：拍桌子）"
          className="flex-1 min-w-0 rounded-lg border border-slate-700/80 bg-[#090d14] px-2.5 py-1.5 text-xs text-slate-100 placeholder:text-slate-500 focus:outline-none focus:border-blue-500"
        />
        <button
          type="button"
          disabled={busy}
          onClick={() => fileRef.current?.click()}
          className="inline-flex items-center gap-1 rounded-lg bg-blue-600 hover:bg-blue-500 disabled:opacity-45 px-3 py-1.5 text-xs font-semibold text-white cursor-pointer"
        >
          {busy ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Upload className="w-3.5 h-3.5" />}
          <span>上传 WAV / MP3</span>
        </button>
      </div>
      <div className="divide-y divide-slate-800 rounded-xl border border-slate-800 bg-[#0c121e]">
        {sfxList.length === 0 ? (
          <p className="px-3 py-6 text-center text-xs text-slate-500">音效库还是空的</p>
        ) : (
          sfxList.map((s) => (
            <div key={s.id} className="flex items-center gap-3 px-3 py-2.5">
              <button
                type="button"
                onClick={() => toggle(s.id, s.url)}
                disabled={!s.exists}
                className="rounded-full border border-cyan-500/40 bg-cyan-500/10 hover:bg-cyan-500/25 disabled:opacity-40 p-1.5 text-cyan-200 cursor-pointer"
              >
                {playingKey === s.id ? <Square className="w-3 h-3 fill-current" /> : <Play className="w-3 h-3 fill-current" />}
              </button>
              <div className="min-w-0 flex-1">
                <div className="flex items-center gap-2">
                  <span className="text-xs font-semibold text-slate-100 truncate">{s.name}</span>
                  <span className="rounded border border-slate-700 px-1 text-[10px] text-slate-400">{s.category}</span>
                  <span className="text-[10px] text-slate-500 tabular-nums">
                    {Number(s.duration || 0).toFixed(2)}s · 音量 {s.defaultVolume}
                  </span>
                </div>
                {s.description ? <p className="text-[11px] text-slate-500 truncate">{s.description}</p> : null}
              </div>
              <span className="hidden md:inline text-[10px] font-mono text-slate-600">{s.id}</span>
              <button
                type="button"
                onClick={() => handleDelete(s)}
                title="删除"
                className="rounded-lg p-1.5 text-slate-500 hover:text-rose-300 hover:bg-rose-500/10 cursor-pointer"
              >
                <Trash2 className="w-3.5 h-3.5" />
              </button>
            </div>
          ))
        )}
      </div>
    </div>
  );
}

export default function AssetLibraryModal({
  open,
  onClose,
  actors = [],
  sfxList = [],
  refImages = [],
  canEditProject = false,
  onToggleActor,
  onRefresh,
}) {
  const { pushToast } = useToast();
  const [tab, setTab] = useState('actors');
  const [formInit, setFormInit] = useState(null);
  const [meta, setMeta] = useState({ templates: [], genres: [], roleTypes: [], aiAvailable: false });
  const [genreFilter, setGenreFilter] = useState('全部');
  const [draft, setDraft] = useState(null);
  const backdropDownRef = useRef(false);

  useEffect(() => {
    if (open && !formInit) setDraft(loadDraft());
  }, [open, formInit]);
  const { playingKey, toggle } = useAudioPreview();

  useEffect(() => {
    if (!open) return;
    fetch('/api/actor-templates')
      .then((r) => (r.ok ? r.json() : null))
      .then((d) => d && setMeta(d))
      .catch(() => {});
  }, [open]);

  useEffect(() => {
    if (!open) return undefined;
    onRefresh?.();
    const onKey = (e) => {
      if (e.key === 'Escape') onClose?.();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);

  if (!open) return null;

  const mountedIds = new Set(refImages.map((r) => r.actorId).filter(Boolean));
  const genreTabs = ['全部', ...(meta.genres || []), '未分类'];
  const visibleActors = actors.filter((a) =>
    genreFilter === '全部' ? true : genreFilter === '未分类' ? !a.genre : a.genre === genreFilter
  );
  const usedTemplates = new Set(actors.map((a) => a.templateId).filter(Boolean));

  const handleDeleteActor = async (a) => {
    if (!window.confirm(`确定从演员库删除「${a.name}」？（已挂载到项目里的角色不受影响）`)) return;
    const r = await fetch(`/api/actors/${encodeURIComponent(a.id)}`, { method: 'DELETE' });
    if (r.ok) {
      pushToast('已删除演员', 'info');
      onRefresh?.();
    }
  };

  return (
    <div
      className="fixed inset-0 z-[70] bg-black/70 backdrop-blur-sm flex items-start justify-center p-4 overflow-y-auto"
      onMouseDown={(e) => {
        // 只有按下和松开都落在遮罩本身时才关闭，避免在输入框里拖选文字拖到外面时误关
        backdropDownRef.current = e.target === e.currentTarget;
      }}
      onMouseUp={(e) => {
        if (backdropDownRef.current && e.target === e.currentTarget) onClose?.();
        backdropDownRef.current = false;
      }}
    >
      <div className="w-full max-w-4xl mt-8 rounded-2xl border border-slate-800 bg-[#0d1320] shadow-2xl shadow-black/60">
        <div className="flex items-center justify-between gap-3 px-5 py-3.5 border-b border-slate-800">
          <div className="flex items-center gap-2">
            <Drama className="w-4 h-4 text-amber-300" />
            <h2 className="text-sm font-bold text-slate-100">🎭 剧组资产库</h2>
            <span className="text-[11px] text-slate-500">跨项目复用的演员与音效</span>
          </div>
          <div className="flex items-center gap-2">
            <div className="flex items-center gap-1 rounded-lg border border-slate-800 bg-[#090d14] p-0.5">
              {[
                { v: 'actors', label: `演员库 (${actors.length})`, Icon: Users },
                { v: 'sfx', label: `音效库 (${sfxList.length})`, Icon: Music },
              ].map(({ v, label, Icon }) => (
                <button
                  key={v}
                  type="button"
                  onClick={() => setTab(v)}
                  className={`inline-flex items-center gap-1 rounded-md px-2.5 py-1 text-xs cursor-pointer ${
                    tab === v ? 'bg-slate-700 text-white' : 'text-slate-400 hover:text-slate-200'
                  }`}
                >
                  <Icon className="w-3.5 h-3.5" />
                  <span>{label}</span>
                </button>
              ))}
            </div>
            <button
              type="button"
              onClick={onClose}
              className="rounded-lg p-1.5 text-slate-400 hover:text-white hover:bg-slate-800 cursor-pointer"
            >
              <X className="w-4 h-4" />
            </button>
          </div>
        </div>

        <div className="p-5 space-y-4">
          {tab === 'actors' ? (
            <>
              {formInit ? (
                <ActorForm
                  key={formInit.id || formInit._k || 'new'}
                  initial={formInit}
                  nav={(() => {
                    if (!formInit.id) return null;
                    const list = visibleActors.some((x) => x.id === formInit.id) ? visibleActors : actors;
                    const i = list.findIndex((x) => x.id === formInit.id);
                    if (i < 0) return null;
                    const n = list.length;
                    return {
                      index: i,
                      total: n,
                      onPrev: () => setFormInit(actorToForm(list[(i - 1 + n) % n])),
                      onNext: () => setFormInit(actorToForm(list[(i + 1) % n])),
                    };
                  })()}
                  templates={meta.templates || []}
                  usedTemplates={usedTemplates}
                  sfxList={sfxList}
                  aiAvailable={meta.aiAvailable}
                  genres={meta.genres || []}
                  roleTypes={meta.roleTypes || []}
                  artStyles={meta.artStyles || []}
                  defaultArtStyle={meta.defaultArtStyle || 'bjd3d'}
                  onCancel={() => setFormInit(null)}
                  onSaved={() => {
                    setFormInit(null);
                    onRefresh?.();
                  }}
                />
              ) : (
                <div className="space-y-2">
                  {draft ? (
                    <div className="flex items-center gap-2 rounded-lg border border-emerald-500/40 bg-emerald-500/10 px-3 py-2 text-xs text-emerald-100">
                      <span className="flex-1">
                        有一个未保存的演员草稿：{draft.name || '未命名'}
                        {draft.imageFilename ? '（已选定妆照）' : ''}
                        {draft.audioFilename ? '（已设计音色）' : ''}
                      </span>
                      <button
                        type="button"
                        onClick={() => setFormInit({ ...draft, _k: Date.now() })}
                        className="rounded-md bg-emerald-600 hover:bg-emerald-500 px-2.5 py-1 text-[11px] font-semibold text-white cursor-pointer"
                      >
                        继续编辑
                      </button>
                      <button
                        type="button"
                        onClick={() => {
                          clearDraft();
                          setDraft(null);
                        }}
                        className="rounded-md border border-slate-600 px-2 py-1 text-[11px] text-slate-300 cursor-pointer"
                      >
                        丢弃
                      </button>
                    </div>
                  ) : null}
                  <div className="flex items-center gap-2 flex-wrap">
                    <button
                      type="button"
                      onClick={() => setFormInit({ ...EMPTY_FORM, _k: Date.now() })}
                      className="inline-flex items-center gap-1.5 rounded-lg bg-blue-600 hover:bg-blue-500 px-3 py-1.5 text-xs font-semibold text-white cursor-pointer"
                    >
                      <Plus className="w-3.5 h-3.5" />
                      <span>新建演员</span>
                    </button>
                    <span className="text-[11px] text-slate-500">可以从 {meta.templates.length} 个短剧角色模板开始，也可以空白新建</span>
                    {!meta.aiAvailable ? (
                      <span className="text-[11px] text-amber-300">未配置 DASHSCOPE_API_KEY，AI 生成不可用</span>
                    ) : null}
                  </div>
                </div>
              )}

              {!formInit ? (
              <>
              <div className="flex items-center gap-1 flex-wrap">
                {genreTabs.map((g) => {
                  const count =
                    g === '全部' ? actors.length : g === '未分类' ? actors.filter((a) => !a.genre).length : actors.filter((a) => a.genre === g).length;
                  if (g !== '全部' && count === 0) return null;
                  return (
                    <button
                      key={g}
                      type="button"
                      onClick={() => setGenreFilter(g)}
                      className={`rounded-full px-2.5 py-0.5 text-[11px] cursor-pointer border ${
                        genreFilter === g
                          ? 'border-blue-400/60 bg-blue-500/20 text-blue-100'
                          : 'border-slate-700 bg-[#090d14] text-slate-400 hover:text-slate-200'
                      }`}
                    >
                      {g} {count}
                    </button>
                  );
                })}
              </div>

              <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-4 gap-3">
                {visibleActors.map((a) => {
                  const mounted =
                    mountedIds.has(a.id) ||
                    Boolean(a.imageFilename && refImages.some((r) => r.filename === a.imageFilename));
                  const full = !mounted && refImages.length >= 5;
                  const openEdit = () => setFormInit(actorToForm(a));
                  const stop = (fn) => (e) => {
                    e.stopPropagation();
                    fn();
                  };
                  return (
                    <div
                      key={a.id}
                      role="button"
                      tabIndex={0}
                      title={`点击编辑「${a.name}」`}
                      onClick={openEdit}
                      onKeyDown={(e) => {
                        if (e.key === 'Enter' || e.key === ' ') {
                          e.preventDefault();
                          openEdit();
                        }
                      }}
                      className={`group rounded-xl border overflow-hidden bg-[#0c121e] flex flex-col cursor-pointer transition-colors hover:border-blue-400/60 focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-500/60 ${
                        mounted ? 'border-emerald-500/50' : 'border-slate-800'
                      }`}
                    >
                      <div className="relative aspect-[3/4] overflow-hidden bg-black">
                        {a.imageUrl ? (
                          <img
                            src={a.imageUrl}
                            alt={a.name}
                            title={a.imageSource ? `定妆照来源：${a.imageSource}` : ''}
                            className="absolute inset-0 w-full h-full object-cover object-top transition-transform duration-300 group-hover:scale-[1.02]"
                          />
                        ) : (
                          <div className="absolute inset-0 flex items-center justify-center text-[11px] text-slate-600">
                            无头像
                          </div>
                        )}
                        {a.hasVoice ? (
                          <button
                            type="button"
                            onClick={stop(() => toggle(a.id, a.audioUrl))}
                            className="absolute bottom-1.5 right-1.5 inline-flex items-center gap-1 rounded-full bg-emerald-950/90 border border-emerald-400/50 px-2 py-0.5 text-[10px] text-emerald-200 cursor-pointer"
                          >
                            {playingKey === a.id ? (
                              <Square className="w-2.5 h-2.5 fill-current" />
                            ) : (
                              <Play className="w-2.5 h-2.5 fill-current" />
                            )}
                            <span>{a.audioDuration}s 原声</span>
                          </button>
                        ) : a.signatureSfxUrl ? (
                          <button
                            type="button"
                            title={a.signatureSfxName}
                            onClick={stop(() => toggle(`sfx:${a.id}`, a.signatureSfxUrl))}
                            className="absolute bottom-1.5 right-1.5 inline-flex items-center gap-1 rounded-full bg-amber-950/90 border border-amber-400/50 px-2 py-0.5 text-[10px] text-amber-200 cursor-pointer"
                          >
                            {playingKey === `sfx:${a.id}` ? (
                              <Square className="w-2.5 h-2.5 fill-current" />
                            ) : (
                              <Play className="w-2.5 h-2.5 fill-current" />
                            )}
                            <span>标志音效</span>
                          </button>
                        ) : (
                          <span className="absolute bottom-1.5 right-1.5 rounded-full bg-slate-950/85 border border-slate-700 px-2 py-0.5 text-[10px] text-slate-400">
                            无台词
                          </span>
                        )}
                      </div>
                      <div className="p-2.5 flex-1 flex flex-col gap-1.5">
                        <div className="flex items-center justify-between gap-1">
                          <span className="text-xs font-bold text-slate-100 truncate">
                            {a.name}
                            {a.roleType ? (
                              <span className="ml-1 rounded border border-slate-700 px-1 text-[9.5px] font-normal text-slate-400">
                                {a.roleType}
                              </span>
                            ) : null}
                          </span>
                          <div className="flex items-center gap-0.5">
                            <button
                              type="button"
                              title="删除"
                              onClick={stop(() => handleDeleteActor(a))}
                              className="rounded p-1 text-slate-500 hover:text-rose-300 cursor-pointer"
                            >
                              <Trash2 className="w-3 h-3" />
                            </button>
                          </div>
                        </div>
                        <p className="text-[11px] leading-snug text-slate-400 line-clamp-2 min-h-[2.4em]" title={a.persona}>
                          {a.persona || '暂无人设备注'}
                        </p>
                        {canEditProject ? (
                          <button
                            type="button"
                            disabled={full || !a.imageUrl}
                            onClick={stop(() => onToggleActor?.(a))}
                            title={full ? '当前项目最多挂载 5 位演员' : ''}
                            className={`mt-auto inline-flex items-center justify-center gap-1 rounded-lg px-2 py-1 text-[11px] font-medium cursor-pointer disabled:opacity-40 disabled:cursor-not-allowed ${
                              mounted
                                ? 'border border-emerald-500/50 bg-emerald-500/15 text-emerald-200 hover:bg-rose-500/15 hover:text-rose-200 hover:border-rose-500/40'
                                : 'border border-slate-700 bg-[#111827] text-slate-200 hover:bg-slate-800'
                            }`}
                          >
                            {mounted ? <UserMinus className="w-3 h-3" /> : <UserPlus className="w-3 h-3" />}
                            <span>{mounted ? '已加入（点击移出）' : '加入当前项目'}</span>
                          </button>
                        ) : null}
                      </div>
                    </div>
                  );
                })}
              </div>
              {actors.length === 0 ? (
                <p className="text-center text-xs text-slate-500 py-6">
                  演员库还是空的，点「新建演员」从短剧角色模板开始建档
                </p>
              ) : null}
              </>
              ) : null}
            </>
          ) : (
            <SfxTab sfxList={sfxList} onRefresh={onRefresh} />
          )}
        </div>
      </div>
    </div>
  );
}
