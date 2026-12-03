// 详情视图右上角：上移 / 下移 / 复制 / 删除
import { ArrowDown, ArrowUp, Copy, Trash2 } from 'lucide-react';

const BASE =
  'rounded-lg border border-slate-800 bg-[#0c121e] hover:border-slate-700 disabled:opacity-35 disabled:cursor-not-allowed p-1.5 text-slate-400 transition-colors cursor-pointer';
const NORMAL = `${BASE} hover:bg-slate-800 hover:text-slate-100`;
const DANGER =
  'rounded-lg border border-slate-800 bg-[#0c121e] hover:bg-rose-500/15 hover:border-rose-500/40 disabled:opacity-35 disabled:cursor-not-allowed p-1.5 text-slate-400 hover:text-rose-300 transition-colors cursor-pointer';

export default function ShotToolbar({ index, total, batchRunning, onMoveUp, onMoveDown, onDuplicate, onDelete }) {
  const buttons = [
    { title: '上移', Icon: ArrowUp, onClick: onMoveUp, disabled: index === 0 || batchRunning, cls: NORMAL },
    { title: '下移', Icon: ArrowDown, onClick: onMoveDown, disabled: index === total - 1 || batchRunning, cls: NORMAL },
    { title: '复制此分镜', Icon: Copy, onClick: onDuplicate, disabled: batchRunning, cls: NORMAL },
    { title: '删除此分镜', Icon: Trash2, onClick: onDelete, disabled: batchRunning, cls: DANGER },
  ];
  return (
    <div className="flex items-center gap-1">
      {buttons.map(({ title, Icon, onClick, disabled, cls }) => (
        <button key={title} type="button" onClick={onClick} disabled={disabled} title={title} className={cls}>
          <Icon className="w-3.5 h-3.5" />
        </button>
      ))}
    </div>
  );
}
