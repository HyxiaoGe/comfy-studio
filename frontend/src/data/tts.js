// 配音/原声判定的统一口径（Step 1/2/3 与 App 共用）

// 本地 H3 / H3 参考直出等“音画直出”模式下，带台词的镜头由视频自带角色原声，无需再走 TTS 旁白
export const isH3NativeSpeech = (mode, videoProvider) => mode === 'video' && videoProvider !== 'bailian';

const hasText = (v) => (v || '').trim().length > 0;

// 该镜头带/将带角色原声台词：
// - 当前引擎是音画直出；或
// - 该镜已经用 H3 参考直出(r2v)拍出带声视频（即使用户随后把顶部引擎切到云端补拍别的镜头，也不应误报缺配音）
export const hasNativeVoice = (shot, nativeSpeech) =>
  hasText(shot.dialogue) && Boolean(nativeSpeech || (shot.videoFilename && shot.videoHasAudio && shot.videoMode === 'r2v'));

// 该镜头需要 TTS 旁白配音（有字幕/旁白文案，且不是原声镜头）
export const needsTts = (shot, nativeSpeech) => hasText(shot.narration) && !hasNativeVoice(shot, nativeSpeech);

// 该镜头“已经有声音”：TTS 已生成，或原声视频已真正拍出（尚未出片时不算已配音）
export const isVoiced = (shot, nativeSpeech) =>
  Boolean(shot.ttsFilename) || (hasNativeVoice(shot, nativeSpeech) && Boolean(shot.videoFilename) && shot.videoHasAudio !== false);

export const formatShotNos = (list) => list.map((s) => `#${String(s.index + 1).padStart(2, '0')}`).join('、');
