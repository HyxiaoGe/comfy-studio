import type { DetectedFace } from '../../api/types';

export interface BoundSourceDisplay {
  label: string;
  thumbUrl: string;
  thumbUrls?: string[];
  sourceAssetId?: string;
  sourceAssetIds?: string[];
  identityId?: string;
  sourceFaceIndex: number;
}

interface Props {
  imageUrl: string;
  detectedFaces: DetectedFace[];
  activeFaceIndex: number;
  bindings: Record<number, BoundSourceDisplay>;
  onSelectFaceIndex: (faceIndex: number) => void;
}

export default function TargetFaceCanvas({
  imageUrl,
  detectedFaces,
  activeFaceIndex,
  bindings,
  onSelectFaceIndex,
}: Props) {
  return (
    <div className="w-full flex items-center justify-center">
      <div className="relative inline-block max-w-full rounded-2xl overflow-hidden border border-slate-800 bg-slate-950 shadow-xl">
        <img
          src={imageUrl}
          alt="Target base"
          className="block max-h-[65vh] w-auto max-w-full object-contain"
        />

        {detectedFaces.map((face) => {
          const isSelected = face.face_index === activeFaceIndex;
          const bound = bindings[face.face_index];
          return (
            <button
              key={face.id}
              type="button"
              onClick={() => onSelectFaceIndex(face.face_index)}
              style={{
                left: `${face.bbox.x * 100}%`,
                top: `${face.bbox.y * 100}%`,
                width: `${face.bbox.w * 100}%`,
                height: `${face.bbox.h * 100}%`,
              }}
              className={`absolute rounded-lg border-2 transition-all cursor-pointer group ${
                bound
                  ? isSelected
                    ? 'border-emerald-400 bg-emerald-400/15 shadow-[0_0_16px_rgba(52,211,153,0.45)]'
                    : 'border-emerald-500/80 bg-emerald-500/10 hover:bg-emerald-500/20'
                  : isSelected
                    ? 'border-indigo-400 bg-indigo-500/15 shadow-[0_0_16px_rgba(129,140,248,0.45)]'
                    : 'border-white/70 bg-black/15 hover:border-indigo-300'
              }`}
              title={`点击配置目标人脸 #${face.face_index + 1}`}
            >
              <span
                className={`absolute -top-6 left-0 inline-flex items-center gap-1 rounded-md px-1.5 py-0.5 text-[11px] font-semibold whitespace-nowrap shadow ${
                  bound ? 'bg-emerald-500 text-slate-950' : 'bg-slate-900/90 text-slate-100'
                }`}
              >
                #{face.face_index + 1}
                {bound ? ` ← ${bound.label}` : ' 待绑定'}
              </span>
            </button>
          );
        })}
      </div>
    </div>
  );
}
