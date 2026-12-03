// 音效库：试听、上传、删除
import { Loader2, Play, Square, Trash2, Upload } from 'lucide-react';
import { useRef, useState } from 'react';
import { useToast } from '../ui/ToastProvider';
import { readJson } from './assetApi';
import { useAudioPreview } from './useAudioPreview';

export function SfxTab({ sfxList, onRefresh }) {
  const { pushToast } = useToast();
  const { playingKey, toggle } = useAudioPreview();
  const [name, setName] = useState('');
  const [busy, setBusy] = useState(false);
  const fileRef = useRef(null);

  const handleUpload = async (file) => {
    if (!file) return;
    setBusy(true);
    try {
      const qs = new URLSearchParams({ name: name.trim() || file.name.replace(/\.[^.]+$/, '') });
      const r = await fetch(`/api/sfx?${qs.toString()}`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/octet-stream', 'X-Filename': encodeURIComponent(file.name) },
        body: file,
      });
      const data = await readJson(r);
      pushToast(`已入库音效「${data.sfx.name}」`, 'success');
      setName('');
      onRefresh?.();
    } catch (e) {
      pushToast(`上传音效失败：${e.message}`, 'error');
    } finally {
      setBusy(false);
    }
  };

  const handleDelete = async (item) => {
    if (!window.confirm(`确定从音效库删除「${item.name}」？`)) return;
    const r = await fetch(`/api/sfx/${encodeURIComponent(item.id)}`, { method: 'DELETE' });
    if (r.ok) {
      pushToast('已删除音效', 'info');
      onRefresh?.();
    }
  };

  return (
    <div className="space-y-3">
      <div className="flex items-center gap-2">
        <input
          ref={fileRef}
          type="file"
          accept=".wav,.mp3,.m4a,.ogg,.flac"
          className="hidden"
          onChange={(e) => {
            handleUpload(e.target.files?.[0]);
            e.target.value = '';
          }}
        />
        <input
          type="text"
          value={name}
          onChange={(e) => setName(e.target.value)}
          placeholder="新音效名称（可选，如：拍桌子）"
          className="flex-1 min-w-0 rounded-lg border border-slate-700/80 bg-[#090d14] px-2.5 py-1.5 text-xs text-slate-100 placeholder:text-slate-500 focus:outline-none focus:border-blue-500"
        />
        <button
          type="button"
          disabled={busy}
          onClick={() => fileRef.current?.click()}
          className="inline-flex items-center gap-1 rounded-lg bg-blue-600 hover:bg-blue-500 disabled:opacity-45 px-3 py-1.5 text-xs font-semibold text-white cursor-pointer"
        >
          {busy ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Upload className="w-3.5 h-3.5" />}
          <span>上传 WAV / MP3</span>
        </button>
      </div>
      <div className="divide-y divide-slate-800 rounded-xl border border-slate-800 bg-[#0c121e]">
        {sfxList.length === 0 ? (
          <p className="px-3 py-6 text-center text-xs text-slate-500">音效库还是空的</p>
        ) : (
          sfxList.map((s) => (
            <div key={s.id} className="flex items-center gap-3 px-3 py-2.5">
              <button
                type="button"
                onClick={() => toggle(s.id, s.url)}
                disabled={!s.exists}
                className="rounded-full border border-cyan-500/40 bg-cyan-500/10 hover:bg-cyan-500/25 disabled:opacity-40 p-1.5 text-cyan-200 cursor-pointer"
              >
                {playingKey === s.id ? <Square className="w-3 h-3 fill-current" /> : <Play className="w-3 h-3 fill-current" />}
              </button>
              <div className="min-w-0 flex-1">
                <div className="flex items-center gap-2">
                  <span className="text-xs font-semibold text-slate-100 truncate">{s.name}</span>
                  <span className="rounded border border-slate-700 px-1 text-[10px] text-slate-400">{s.category}</span>
                  <span className="text-[10px] text-slate-500 tabular-nums">
                    {Number(s.duration || 0).toFixed(2)}s · 音量 {s.defaultVolume}
                  </span>
                </div>
                {s.description ? <p className="text-[11px] text-slate-500 truncate">{s.description}</p> : null}
              </div>
              <span className="hidden md:inline text-[10px] font-mono text-slate-600">{s.id}</span>
              <button
                type="button"
                onClick={() => handleDelete(s)}
                title="删除"
                className="rounded-lg p-1.5 text-slate-500 hover:text-rose-300 hover:bg-rose-500/10 cursor-pointer"
              >
                <Trash2 className="w-3.5 h-3.5" />
              </button>
            </div>
          ))
        )}
      </div>
    </div>
  );
}
