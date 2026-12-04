import { Columns2, Download, MoveHorizontal } from 'lucide-react';
import { useRef, useState } from 'react';

interface Props {
  beforeUrl: string;
  afterUrl: string;
  downloadName?: string;
}

export default function BeforeAfterSlider({
  beforeUrl,
  afterUrl,
  downloadName = 'comfy_studio_swap.png',
}: Props) {
  const [position, setPosition] = useState(50);
  const [mode, setMode] = useState<'slider' | 'side'>('slider');
  const containerRef = useRef<HTMLDivElement | null>(null);
  const draggingRef = useRef(false);

  const updateFromClientX = (clientX: number) => {
    const el = containerRef.current;
    if (!el) return;
    const rect = el.getBoundingClientRect();
    const pct = ((clientX - rect.left) / Math.max(1, rect.width)) * 100;
    setPosition(Math.max(0, Math.min(100, pct)));
  };

  return (
    <div className="space-y-3">
      <div className="flex items-center justify-between">
        <div className="inline-flex rounded-lg border border-slate-800 bg-slate-900/90 p-0.5 text-xs">
          <button
            type="button"
            onClick={() => setMode('slider')}
            className={`inline-flex items-center gap-1.5 rounded-md px-2.5 py-1 transition ${
              mode === 'slider' ? 'bg-indigo-600 text-white' : 'text-slate-400 hover:text-slate-200'
            }`}
          >
            <MoveHorizontal className="h-3.5 w-3.5" />
            滑动对比
          </button>
          <button
            type="button"
            onClick={() => setMode('side')}
            className={`inline-flex items-center gap-1.5 rounded-md px-2.5 py-1 transition ${
              mode === 'side' ? 'bg-indigo-600 text-white' : 'text-slate-400 hover:text-slate-200'
            }`}
          >
            <Columns2 className="h-3.5 w-3.5" />
            并排对比
          </button>
        </div>

        <a
          href={afterUrl}
          download={downloadName}
          className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-600 px-3.5 py-1.5 text-xs font-medium text-white hover:bg-emerald-500 transition"
        >
          <Download className="h-3.5 w-3.5" />
          下载高清成图
        </a>
      </div>

      {mode === 'side' ? (
        <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
          <div className="relative rounded-2xl border border-slate-800 bg-slate-950 overflow-hidden">
            <img src={beforeUrl} alt="Before" className="w-full max-h-[62vh] object-contain mx-auto" />
            <span className="absolute top-3 left-3 rounded-md bg-black/70 px-2 py-0.5 text-[11px] text-slate-300">
              原底图 (Before)
            </span>
          </div>
          <div className="relative rounded-2xl border border-indigo-500/40 bg-slate-950 overflow-hidden">
            <img src={afterUrl} alt="After" className="w-full max-h-[62vh] object-contain mx-auto" />
            <span className="absolute top-3 left-3 rounded-md bg-indigo-600/90 px-2 py-0.5 text-[11px] text-white">
              换脸成图 (After)
            </span>
          </div>
        </div>
      ) : (
        <div
          ref={containerRef}
          onPointerDown={(e) => {
            draggingRef.current = true;
            updateFromClientX(e.clientX);
          }}
          onPointerMove={(e) => {
            if (draggingRef.current) updateFromClientX(e.clientX);
          }}
          onPointerUp={() => {
            draggingRef.current = false;
          }}
          onPointerLeave={() => {
            draggingRef.current = false;
          }}
          className="relative select-none cursor-ew-resize rounded-2xl border border-slate-800 bg-slate-950 overflow-hidden flex items-center justify-center"
        >
          <img
            src={afterUrl}
            alt="Swapped After"
            draggable={false}
            className="block max-h-[66vh] w-auto max-w-full object-contain pointer-events-none"
          />

          <div
            className="absolute inset-0 flex items-center justify-center pointer-events-none"
            style={{ clipPath: `inset(0 ${100 - position}% 0 0)` }}
          >
            <img
              src={beforeUrl}
              alt="Original Before"
              draggable={false}
              className="block max-h-[66vh] w-auto max-w-full object-contain"
            />
          </div>

          <div
            className="absolute top-0 bottom-0 w-0.5 bg-white shadow-[0_0_10px_rgba(255,255,255,0.8)] pointer-events-none"
            style={{ left: `${position}%` }}
          >
            <div className="absolute top-1/2 -translate-x-1/2 -translate-y-1/2 h-8 w-8 rounded-full bg-white text-slate-900 shadow-lg flex items-center justify-center">
              <MoveHorizontal className="h-4 w-4" />
            </div>
          </div>

          <span className="absolute top-3 left-3 rounded-md bg-black/70 px-2.5 py-1 text-xs text-slate-200 pointer-events-none">
            原底图
          </span>
          <span className="absolute top-3 right-3 rounded-md bg-indigo-600/90 px-2.5 py-1 text-xs text-white pointer-events-none">
            换脸结果
          </span>
        </div>
      )}
    </div>
  );
}
