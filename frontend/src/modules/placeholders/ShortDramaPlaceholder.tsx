import { Archive, Clapperboard, Database, GitBranch } from 'lucide-react';
import { Link } from 'react-router-dom';

export default function ShortDramaPlaceholder() {
  return (
    <div className="max-w-3xl mx-auto px-6 py-14 space-y-6">
      <div className="inline-flex items-center gap-2 rounded-full border border-amber-500/30 bg-amber-500/10 px-3 py-1 text-xs font-medium text-amber-300">
        <Clapperboard className="h-3.5 w-3.5" />
        V2 业务模块待迁回
      </div>

      <h1 className="text-2xl font-bold text-white">AI 短剧分镜工坊（架构升级准备中）</h1>
      <p className="text-sm text-slate-400 leading-relaxed">
        原 V2 短剧代码、导演助手 Agent、TOML 提示词库（prompts/）与 MiniMax H3 / FLUX Kontext 工作流已完整归档保存至仓库{' '}
        <code className="text-slate-200 bg-slate-800 px-1.5 py-0.5 rounded">legacy/</code>{' '}
        目录（Git 标签 <code className="text-slate-200 bg-slate-800 px-1.5 py-0.5 rounded">v2-legacy-short-drama</code>）。
      </p>

      <div className="grid grid-cols-1 sm:grid-cols-3 gap-4 pt-2">
        <div className="rounded-xl border border-slate-800 bg-slate-900/50 p-4 space-y-2">
          <Database className="h-5 w-5 text-emerald-400" />
          <div className="text-sm font-semibold text-slate-100">告别并发写覆盖</div>
          <p className="text-xs text-slate-400">
            迁回后分镜与抽卡版本（Takes）将采用规范化 PostgreSQL 关系表，彻底解决旧版单文件 JSON 冲突。
          </p>
        </div>
        <div className="rounded-xl border border-slate-800 bg-slate-900/50 p-4 space-y-2">
          <GitBranch className="h-5 w-5 text-indigo-400" />
          <div className="text-sm font-semibold text-slate-100">演员库跨业务互通</div>
          <p className="text-xs text-slate-400">
            换脸模块沉淀的公共人物档案可直接选作短剧锁脸参演角色，无需重复上传定妆照。
          </p>
        </div>
        <div className="rounded-xl border border-slate-800 bg-slate-900/50 p-4 space-y-2">
          <Archive className="h-5 w-5 text-amber-400" />
          <div className="text-sm font-semibold text-slate-100">资产零丢失保留</div>
          <p className="text-xs text-slate-400">
            顶层保留全部 workflows/ 与 prompts/*.toml 规则包，后续可按模块稳步接入新底座。
          </p>
        </div>
      </div>

      <div className="pt-2">
        <Link
          to="/face-swap"
          className="inline-flex items-center gap-2 rounded-xl bg-indigo-600 px-4 py-2.5 text-sm font-medium text-white hover:bg-indigo-500 transition"
        >
          前往当前主推：图片 AI 换脸工坊
        </Link>
      </div>
    </div>
  );
}
