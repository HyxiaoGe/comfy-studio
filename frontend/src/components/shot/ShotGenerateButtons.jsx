// 详情视图右下角的生成按钮：重绘静态图、H3 参考直出、本地 H3、云端万相（按可用的引擎显示）
import { Cloud, RefreshCw, UserCheck, Video } from 'lucide-react';

const BTN =
  'inline-flex items-center gap-1.5 rounded-lg border disabled:opacity-40 disabled:cursor-not-allowed px-3 py-1.5 text-xs font-medium transition-colors cursor-pointer';

export default function ShotGenerateButtons({
  mode,
  media,
  refCount,
  h3Ref2vReady,
  videoWorkflowLoaded,
  cloudVideoConfigured,
  cloudKeepAudio,
  onReroll,
  onGenerateRefVideo,
  onGenerateVideo,
  onGenerateCloudVideo,
}) {
  const { imgBusy, vidBusy, isBusy, hasImage, hasVideo } = media;
  const cloudPrice = cloudKeepAudio ? '有声 0.30元/秒' : '无声省钱 0.15元/秒';
  return (
    <div className="flex items-center gap-2 flex-wrap">
      {mode !== 'video' ? (
        <button
          type="button"
          onClick={onReroll}
          disabled={isBusy}
          className={`${BTN} border-slate-700/80 bg-[#0c121e] hover:bg-slate-800 hover:border-slate-600 text-slate-200`}
        >
          <RefreshCw className={`w-3.5 h-3.5 text-blue-400 ${imgBusy ? 'animate-spin' : ''}`} />
          <span>仅重绘此镜</span>
        </button>
      ) : null}

      {refCount > 0 && h3Ref2vReady ? (
        <button
          type="button"
          onClick={() => onGenerateRefVideo?.()}
          disabled={isBusy}
          title="跳过静态首帧姿势限制，直接将 Step 1 单人角色参考图喂给本地 MiniMax H3 Ref2VA（免费）生成有声视频"
          className={`${BTN} border-emerald-500/40 bg-emerald-500/15 hover:bg-emerald-500/30 text-emerald-200`}
        >
          <UserCheck className={`w-3.5 h-3.5 text-emerald-300 ${vidBusy ? 'animate-pulse' : ''}`} />
          <span>H3 参考直出</span>
        </button>
      ) : null}

      {videoWorkflowLoaded ? (
        <button
          type="button"
          onClick={() => onGenerateVideo?.(hasImage)}
          disabled={isBusy}
          title={
            hasImage
              ? '以当前分镜图为首帧，使用本地 MiniMax H3（免费）生成动态视频'
              : '使用本地 MiniMax H3（免费）文生视频'
          }
          className={`${BTN} border-indigo-500/45 bg-indigo-500/15 hover:bg-indigo-500/30 text-indigo-200`}
        >
          <Video className={`w-3.5 h-3.5 text-indigo-300 ${vidBusy ? 'animate-pulse' : ''}`} />
          <span>{hasVideo ? '本地重拍 (H3)' : hasImage ? '首帧图生 (H3)' : '本地生视频 (H3)'}</span>
        </button>
      ) : null}

      {cloudVideoConfigured ? (
        <button
          type="button"
          onClick={() => onGenerateCloudVideo?.(hasImage)}
          disabled={isBusy}
          title={
            hasImage
              ? `使用阿里云百炼万相单镜图生视频（当前：${cloudPrice}）`
              : `使用阿里云百炼万相单镜参考/文生视频（当前：${cloudPrice}）`
          }
          className={`${BTN} border-sky-500/40 bg-sky-500/15 hover:bg-sky-500/30 text-sky-200`}
        >
          <Cloud className={`w-3.5 h-3.5 text-sky-300 ${vidBusy ? 'animate-pulse' : ''}`} />
          <span>{hasImage ? '云端图生 (万相)' : '云端视频 (万相)'}</span>
        </button>
      ) : null}
    </div>
  );
}
