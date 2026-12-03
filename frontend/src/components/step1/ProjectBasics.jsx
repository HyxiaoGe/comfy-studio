// 项目名称与生成模式
import { CREATION_MODES } from '../../data/presets';
import SegmentedControl from '../ui/SegmentedControl';

export default function ProjectBasics({
  mode,
  onModeChange,
  onTitleChange,
  title,
}) {
  return (
    <div className="space-y-3">
      <div>
        <label htmlFor="step1-title" className="block text-xs font-semibold text-slate-300 mb-1.5">
          项目名称
        </label>
        <input
          id="step1-title"
          type="text"
          value={title}
          onChange={(e) => onTitleChange(e.target.value)}
          placeholder="输入项目标题…"
          className="w-full rounded-xl border border-slate-700/80 bg-[#0c121e] px-3 py-2 text-sm font-medium text-slate-100 placeholder:text-slate-500 focus:outline-none focus:border-blue-500"
        />
      </div>

      {onModeChange ? (
        <div>
          <div className="flex items-baseline justify-between mb-1.5">
            <span className="text-xs font-semibold text-slate-300">生成模式</span>
            <span className="text-[11px] text-slate-500">
              {mode === 'video' ? '直出动态音画视频' : '绘本生图 + 运镜'}
            </span>
          </div>
          <SegmentedControl
            fullWidth
            size="sm"
            variant="subtle"
            value={mode}
            onChange={onModeChange}
            options={CREATION_MODES}
          />
        </div>
      ) : null}
    </div>
  );
}
