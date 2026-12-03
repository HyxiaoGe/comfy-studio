// 成片画幅与高级生图参数（Seed / 负提示词）
import { Ban, Dices } from 'lucide-react';
import { ASPECT_RATIOS } from '../../data/presets';
import Collapsible from '../ui/Collapsible';
import PromptTagsField from '../ui/PromptTagsField';
import SegmentedControl from '../ui/SegmentedControl';
import ToggleSwitch from '../ui/ToggleSwitch';

export default function ShootingSettings({
  aspectValue,
  autoRandomize,
  negativePrompt,
  onAspectChange,
  onAutoRandomizeChange,
  onNegativeChange,
  onRandomSeed,
  onSeedChange,
  seed,
}) {
  return (
    <>
      <div>
        <div className="flex items-baseline justify-between mb-1.5">
          <span className="text-xs font-semibold text-slate-300">成片画幅</span>
          <span className="text-[11px] text-slate-500">
            {ASPECT_RATIOS.find((a) => a.value === aspectValue)?.hint || '1344×768'}
          </span>
        </div>
        <SegmentedControl
          fullWidth
          size="sm"
          variant="subtle"
          value={aspectValue}
          onChange={onAspectChange}
          options={ASPECT_RATIOS.map((a) => ({
            value: a.value,
            label: a.shortLabel,
            title: `${a.shortLabel} (${a.hint})`,
          }))}
        />
      </div>

      {/* Advanced SDXL Settings */}
      <Collapsible title="高级生图参数（Seed / 负提示词）" icon={Ban}>
        <div className="space-y-3 pt-1">
          <div className="space-y-1.5">
            <div className="flex items-baseline justify-between">
              <label htmlFor="step1-seed" className="text-xs font-medium text-slate-300">
                全局种子（Seed）
              </label>
              <span className="text-[11px] text-slate-500">同种子保持角色连贯</span>
            </div>
            <div className="flex items-center gap-2">
              <input
                id="step1-seed"
                type="number"
                value={seed}
                onChange={(e) => onSeedChange(Number(e.target.value) || 0)}
                className="flex-1 min-w-0 rounded-lg border border-slate-700/80 bg-[#090d14] px-3 py-1.5 text-xs tabular-nums text-slate-100 focus:outline-none focus:border-blue-500"
              />
              <button
                type="button"
                onClick={onRandomSeed}
                className="inline-flex items-center gap-1 rounded-lg border border-slate-700/80 bg-[#090d14] hover:bg-slate-800 px-2.5 py-1.5 text-xs text-slate-200 cursor-pointer"
              >
                <Dices className="w-3.5 h-3.5 text-blue-400" />
                <span>随机</span>
              </button>
            </div>
            <ToggleSwitch
              checked={autoRandomize}
              onChange={onAutoRandomizeChange}
              label="批量生成前自动换新种子"
            />
          </div>

          <PromptTagsField
            value={negativePrompt}
            onChange={onNegativeChange}
            label="负提示词 (Negative Prompt)"
            placeholder="点击填写需要屏蔽的画面元素…"
            tone="rose"
            compact
            minHeight={44}
          />
        </div>
      </Collapsible>
    </>
  );
}
