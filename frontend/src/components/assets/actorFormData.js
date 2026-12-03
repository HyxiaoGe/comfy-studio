// 演员表单：空表单、从模板 / 已有演员生成表单、本地草稿


export const EMPTY_FORM = {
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
export function isNonAiActor(f) {
  if (!f?.id) return false;
  const aiMade = String(f.imageSource || '').startsWith('qwen-image') || f.appearance || f.voicePrompt || f.templateId;
  return !aiMade;
}

export const DRAFT_KEY = 'comfy_studio_actor_draft_v1';

export function loadDraft() {
  try {
    const d = JSON.parse(localStorage.getItem(DRAFT_KEY) || 'null');
    return d && typeof d === 'object' ? d : null;
  } catch {
    return null;
  }
}

export function clearDraft() {
  try {
    localStorage.removeItem(DRAFT_KEY);
  } catch {
    // ignore
  }
}

export const GENDERS = ['男', '女'];

export const AGE_GROUPS = ['少年', '青年', '中年', '老年'];
