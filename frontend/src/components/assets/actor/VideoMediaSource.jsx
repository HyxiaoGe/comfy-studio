// 素材来源「从影视片段提取」：拖入视频、截取定妆照、降噪提取原声
import { Camera, Film, Loader2, Mic } from 'lucide-react';

export default function VideoMediaSource({
  audioDur,
  audioStart,
  busy,
  denoise,
  dragOver,
  handleCaptureFrame,
  handleExtractVoice,
  handleStageVideo,
  setAudioDur,
  setAudioStart,
  setDenoise,
  setDragOver,
  setStaged,
  staged,
  vidInputRef,
  videoRef,
}) {
  return (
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
  );
}
