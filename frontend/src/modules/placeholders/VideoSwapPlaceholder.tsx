import { CheckCircle2, Film, Layers, Users } from 'lucide-react';
import { Link } from 'react-router-dom';

export default function VideoSwapPlaceholder() {
  return (
    <div className="max-w-3xl mx-auto px-6 py-14 space-y-6">
      <div className="inline-flex items-center gap-2 rounded-full border border-indigo-500/30 bg-indigo-500/10 px-3 py-1 text-xs font-medium text-indigo-300">
        <Film className="h-3.5 w-3.5" />
        Phase 2 规划模块 · 底座已就绪
      </div>

      <h1 className="text-2xl font-bold text-white">视频 AI 换脸工坊</h1>
      <p className="text-sm text-slate-400 leading-relaxed">
        本工坊与「图片 AI 换脸」共享同一套平台基建底座：人物档案（Identities）、对象存储（MinIO）、通用异步任务引擎（Tasks + SSE）以及双模式算力网关。待单图换脸效果与交互打磨成熟后，无需改动核心表结构即可直接点亮。
      </p>

      <div className="grid grid-cols-1 sm:grid-cols-3 gap-4 pt-2">
        <div className="rounded-xl border border-slate-800 bg-slate-900/50 p-4 space-y-2">
          <Users className="h-5 w-5 text-emerald-400" />
          <div className="text-sm font-semibold text-slate-100">复用公共人物库</div>
          <p className="text-xs text-slate-400">
            在图片换脸中录入的所有源人脸分身，可直接作为视频换脸的目标替换身份。
          </p>
        </div>
        <div className="rounded-xl border border-slate-800 bg-slate-900/50 p-4 space-y-2">
          <Layers className="h-5 w-5 text-indigo-400" />
          <div className="text-sm font-semibold text-slate-100">人脸轨迹框选映射</div>
          <p className="text-xs text-slate-400">
            将单帧 target_face_index 无缝扩展为视频关键帧人脸轨迹（Face Track）映射。
          </p>
        </div>
        <div className="rounded-xl border border-slate-800 bg-slate-900/50 p-4 space-y-2">
          <CheckCircle2 className="h-5 w-5 text-violet-400" />
          <div className="text-sm font-semibold text-slate-100">独立长任务队列</div>
          <p className="text-xs text-slate-400">
            通过 ARQ 独立优先级队列调度内网 GPU 视频节点或联网 API，不阻塞秒级图片任务。
          </p>
        </div>
      </div>

      <div className="pt-2">
        <Link
          to="/face-swap"
          className="inline-flex items-center gap-2 rounded-xl bg-indigo-600 px-4 py-2.5 text-sm font-medium text-white hover:bg-indigo-500 transition"
        >
          返回「图片 AI 换脸」工坊
        </Link>
      </div>
    </div>
  );
}
