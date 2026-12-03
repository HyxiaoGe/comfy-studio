// 公共画风前缀、画风胶囊与自定义胶囊
import { BookmarkPlus, X } from 'lucide-react';
import { STYLE_CHIPS } from '../../data/presets';
import PromptTagsField from '../ui/PromptTagsField';

export default function StylePrefixPanel({
  chipName,
  customChips,
  handleSaveChip,
  onPrefixChange,
  onRemoveCustomChip,
  prefix,
  refImages,
  setChipName,
}) {
  return (
    <div>
      <PromptTagsField
        value={prefix}
        onChange={onPrefixChange}
        label={refImages.length > 0 ? '公共画风与镜头光影（英文）' : '公共画风 / 主角设定（英文）'}
        hint={refImages.length > 0 ? '人物外貌由参考图锁定' : '自动拼到每镜前'}
        placeholder={
          refImages.length > 0
            ? '仅填写纯视觉风格与光影质感（勿写人物发型/衣服，避免与参考图冲突）…'
            : '点击填写统一画风 + 主角外貌英文描述（逗号分隔）…'
        }
        tone="blue"
        minHeight={56}
      />

      <div className="flex flex-wrap gap-1.5 mt-2">
        {STYLE_CHIPS.map((c) => (
          <button
            key={c.id}
            type="button"
            title={c.prefix}
            onClick={() => onPrefixChange(c.prefix)}
            className="rounded-full border border-blue-500/30 bg-blue-500/10 hover:bg-blue-500/25 px-2.5 py-1 text-[11px] font-medium text-blue-300 hover:text-white transition-colors cursor-pointer"
          >
            {c.label}
          </button>
        ))}
        {customChips.map((c, idx) => (
          <span
            key={`${c.label}_${idx}`}
            title={c.prefix}
            className="inline-flex items-center gap-1 rounded-full border border-cyan-500/35 bg-cyan-500/10 hover:bg-cyan-500/20 pl-2.5 pr-1.5 py-1 text-[11px] font-medium text-cyan-200"
          >
            <button
              type="button"
              onClick={() => onPrefixChange(c.prefix)}
              className="cursor-pointer hover:text-white"
            >
              {c.label}
            </button>
            <button
              type="button"
              onClick={() => onRemoveCustomChip(idx)}
              title="删除胶囊"
              className="rounded-full p-0.5 text-cyan-300/70 hover:text-rose-300 cursor-pointer"
            >
              <X className="w-3 h-3" />
            </button>
          </span>
        ))}
      </div>

      <div className="flex items-center gap-2 mt-2.5">
        <input
          type="text"
          value={chipName}
          onChange={(e) => setChipName(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === 'Enter') handleSaveChip();
          }}
          placeholder="保存为自定义画风胶囊…"
          className="flex-1 min-w-0 rounded-lg border border-slate-700/80 bg-[#0c121e] px-2.5 py-1.5 text-xs text-slate-200 placeholder-slate-500 focus:outline-none focus:border-blue-500"
        />
        <button
          type="button"
          onClick={handleSaveChip}
          disabled={!chipName.trim() || !prefix.trim()}
          className="inline-flex items-center gap-1 rounded-lg border border-slate-700/80 bg-[#0c121e] hover:bg-slate-800 disabled:opacity-40 px-2.5 py-1.5 text-xs font-medium text-slate-200 shrink-0 cursor-pointer"
        >
          <BookmarkPlus className="w-3.5 h-3.5 text-cyan-400" />
          <span>保存</span>
        </button>
      </div>
    </div>
  );
}
