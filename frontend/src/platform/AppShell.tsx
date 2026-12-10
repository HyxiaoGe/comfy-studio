import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  Clapperboard,
  Cpu,
  Dices,
  Eraser,
  Film,
  Globe,
  History,
  ShieldCheck,
  Sparkles,
  Users,
} from 'lucide-react';
import type { ReactNode } from 'react';
import { NavLink } from 'react-router-dom';
import { studioApi } from '../api/client';
import type { Identity, NetworkMode, TaskItem } from '../api/types';
import ComputeSettingsModal from './ComputeSettingsModal';
import IdentitiesModal from './IdentitiesModal';
import PrivacyPurgeModal from './PrivacyPurgeModal';
import { usePlatformUIStore } from './store';
import TasksDrawer from './TasksDrawer';

interface Props {
  children: ReactNode;
  onSelectIdentity?: (identity: Identity) => void;
  onSelectTask?: (task: TaskItem) => void;
}

const NAV_ITEMS = [
  {
    to: '/universe',
    label: '平行宇宙写真',
    badge: '高可玩',
    badgeColor: 'bg-amber-500/20 text-amber-300 border-amber-500/35',
    icon: Dices,
  },
  {
    to: '/face-swap',
    label: '图片 AI 换脸',
    badge: 'V2.3',
    badgeColor: 'bg-indigo-500/20 text-indigo-300 border-indigo-500/30',
    icon: Sparkles,
  },
  {
    to: '/video-swap',
    label: '视频 AI 换脸',
    badge: 'Phase 2',
    badgeColor: 'bg-slate-800 text-slate-400 border-slate-700',
    icon: Film,
  },
  {
    to: '/short-drama',
    label: '短剧分镜工坊',
    badge: '待迁回',
    badgeColor: 'bg-amber-500/15 text-amber-300 border-amber-500/30',
    icon: Clapperboard,
  },
];

export default function AppShell({ children, onSelectIdentity, onSelectTask }: Props) {
  const qc = useQueryClient();
  const {
    identitiesModalOpen,
    tasksDrawerOpen,
    computeModalOpen,
    privacyModalOpen,
    setIdentitiesModalOpen,
    setTasksDrawerOpen,
    setComputeModalOpen,
    setPrivacyModalOpen,
  } = usePlatformUIStore();

  const { data: providersData } = useQuery({
    queryKey: ['providers-status'],
    queryFn: studioApi.getProvidersStatus,
    refetchInterval: 15000,
  });

  const { data: identities = [] } = useQuery({
    queryKey: ['identities'],
    queryFn: studioApi.listIdentities,
  });

  const modeMut = useMutation({
    mutationFn: (mode: NetworkMode) => studioApi.patchSettings({ network_mode: mode }),
    onSuccess: async () => {
      await qc.invalidateQueries({ queryKey: ['providers-status'] });
      await qc.invalidateQueries({ queryKey: ['runtime-settings'] });
    },
  });

  const networkMode = providersData?.network_mode ?? 'lan_only';
  const lanComfy = providersData?.providers.find((p) => p.name === 'lan_comfyui');

  return (
    <div className="min-h-screen flex bg-[#070b12] text-slate-100">
      {/* Left Modular Navigation Sidebar */}
      <aside className="w-60 shrink-0 border-r border-slate-800/80 bg-[#0a0f1a] flex flex-col">
        <div className="h-15 flex items-center gap-2.5 px-5 border-b border-slate-800/80">
          <div className="h-8 w-8 rounded-xl bg-gradient-to-br from-indigo-500 to-violet-600 flex items-center justify-center shadow-lg shadow-indigo-500/20">
            <Sparkles className="h-4 w-4 text-white" />
          </div>
          <div>
            <div className="text-sm font-bold tracking-tight text-white">Comfy Studio</div>
            <div className="text-[10px] text-slate-400">V3 多业务视觉平台</div>
          </div>
        </div>

        <div className="p-3 flex-1 space-y-1">
          <div className="px-2.5 py-1.5 text-[10px] font-semibold uppercase tracking-wider text-slate-500">
            创作工坊 (Modules)
          </div>
          {NAV_ITEMS.map((item) => {
            const Icon = item.icon;
            return (
              <NavLink
                key={item.to}
                to={item.to}
                className={({ isActive }) =>
                  `flex items-center justify-between rounded-xl px-3 py-2.5 text-sm transition ${
                    isActive
                      ? 'bg-indigo-600/15 text-indigo-200 border border-indigo-500/30 font-medium'
                      : 'text-slate-400 hover:bg-slate-800/60 hover:text-slate-200 border border-transparent'
                  }`
                }
              >
                <span className="flex items-center gap-2.5">
                  <Icon className="h-4 w-4" />
                  {item.label}
                </span>
                <span className={`rounded-md border px-1.5 py-0.5 text-[10px] ${item.badgeColor}`}>
                  {item.badge}
                </span>
              </NavLink>
            );
          })}
        </div>

        <div className="p-3 border-t border-slate-800/80 space-y-1.5">
          <button
            type="button"
            onClick={() => setIdentitiesModalOpen(true)}
            className="w-full flex items-center justify-between rounded-xl px-3 py-2 text-xs text-slate-300 hover:bg-slate-800/70 transition"
          >
            <span className="flex items-center gap-2">
              <Users className="h-4 w-4 text-indigo-400" />
              公共人物库
            </span>
            <span className="rounded-full bg-slate-800 px-2 py-0.5 text-[11px] text-slate-400">
              {identities.length}
            </span>
          </button>

          <button
            type="button"
            onClick={() => setTasksDrawerOpen(true)}
            className="w-full flex items-center justify-between rounded-xl px-3 py-2 text-xs text-slate-300 hover:bg-slate-800/70 transition"
          >
            <span className="flex items-center gap-2">
              <History className="h-4 w-4 text-slate-400" />
              异步任务中心
            </span>
          </button>
        </div>
      </aside>

      {/* Main Content Area */}
      <div className="flex-1 flex flex-col min-w-0">
        {/* Top Platform Status Bar */}
        <header className="h-15 shrink-0 border-b border-slate-800/80 bg-[#090e18]/90 backdrop-blur-md px-6 flex items-center justify-between gap-4">
          <div className="flex items-center gap-3">
            {/* Dual Network Mode Segmented Switch */}
            <div className="inline-flex items-center rounded-xl border border-slate-800 bg-slate-900/90 p-0.5">
              <button
                type="button"
                disabled={modeMut.isPending}
                onClick={() => modeMut.mutate('lan_only')}
                className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-medium transition ${
                  networkMode === 'lan_only'
                    ? 'bg-emerald-500/20 text-emerald-300 border border-emerald-500/40 shadow-xs'
                    : 'text-slate-400 hover:text-slate-200 border border-transparent'
                }`}
                title="物理阻断一切公网 API 与云端连接，数据 100% 不出局域网"
              >
                <ShieldCheck className="h-3.5 w-3.5" />
                局域网模式（不出网）
              </button>
              <button
                type="button"
                disabled={modeMut.isPending}
                onClick={() => modeMut.mutate('online')}
                className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-medium transition ${
                  networkMode === 'online'
                    ? 'bg-indigo-500/25 text-indigo-200 border border-indigo-500/40 shadow-xs'
                    : 'text-slate-400 hover:text-slate-200 border border-transparent'
                }`}
                title="允许调用商用云 API 与 AutoDL 弹性显卡"
              >
                <Globe className="h-3.5 w-3.5" />
                联网增强模式
              </button>
            </div>
          </div>

          <div className="flex items-center gap-2.5">
            {/* One-Click Privacy Purge Button */}
            <button
              type="button"
              onClick={() => setPrivacyModalOpen(true)}
              className="inline-flex items-center gap-1.5 rounded-xl border border-rose-500/30 bg-rose-500/10 px-3 py-1.5 text-xs font-medium text-rose-300 hover:bg-rose-500/20 hover:border-rose-500/50 transition cursor-pointer"
              title="一键物理销毁本机与 3060 算力机上的全部上传原图、生成结果及任务痕迹"
            >
              <Eraser className="h-3.5 w-3.5" />
              一键彻底清理
            </button>

            {/* Live 3060 ComfyUI Probe Pill */}
            <button
              type="button"
              onClick={() => setComputeModalOpen(true)}
              className="inline-flex items-center gap-2 rounded-xl border border-slate-800 bg-slate-900/80 px-3.5 py-1.5 text-xs hover:border-slate-700 transition"
            >
              <span
                className={`h-2 w-2 rounded-full ${
                  lanComfy?.available ? 'bg-emerald-400 shadow-[0_0_8px_#34d399]' : 'bg-amber-400'
                }`}
              />
              <Cpu className="h-3.5 w-3.5 text-slate-400" />
              <span className="text-slate-200 font-medium">
                {lanComfy?.available
                  ? lanComfy.details?.v2_pro_ready
                    ? '3060 在线 · V2.3 无痕引擎就绪'
                    : '3060 在线 · 换脸引擎就绪'
                  : '算力节点配置 / 状态'}
              </span>
            </button>
          </div>
        </header>

        <main className="flex-1 overflow-y-auto">{children}</main>
      </div>

      <ComputeSettingsModal open={computeModalOpen} onClose={() => setComputeModalOpen(false)} />
      <IdentitiesModal
        open={identitiesModalOpen}
        onClose={() => setIdentitiesModalOpen(false)}
        onSelectIdentity={onSelectIdentity}
      />
      <TasksDrawer
        open={tasksDrawerOpen}
        onClose={() => setTasksDrawerOpen(false)}
        onSelectTask={onSelectTask}
      />
      <PrivacyPurgeModal
        open={privacyModalOpen}
        onClose={() => setPrivacyModalOpen(false)}
      />
    </div>
  );
}
