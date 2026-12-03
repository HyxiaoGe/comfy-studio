// 素材来源「上传图片 + 音频」
import { Loader2, Mic, Upload } from 'lucide-react';

export default function UploadMediaSource({
  audInputRef,
  audioDur,
  audioStart,
  busy,
  handleUploadAudio,
  handleUploadImage,
  imgInputRef,
  setAudioStart,
}) {
  return (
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
  );
}
