import { create } from 'zustand';
import type {
  DetectedFace,
  HyperSwapModelChoice,
  Identity,
  MediaAsset,
  ProviderChoice,
  RestoreModelChoice,
  TaskItem,
} from '../../api/types';
import type { BoundSourceDisplay } from './TargetFaceCanvas';

export function pickPrimaryFaceIndex(faces: DetectedFace[]): number {
  if (!faces || faces.length === 0) return 0;
  let best = faces[0];
  let bestArea = best.bbox.w * best.bbox.h;
  for (const f of faces) {
    const area = f.bbox.w * f.bbox.h;
    if (area > bestArea) {
      best = f;
      bestArea = area;
    }
  }
  return best.face_index;
}

interface FaceSwapState {
  activeSource: BoundSourceDisplay | null;
  targetAsset: MediaAsset | null;
  activeFaceIndex: number;
  bindings: Record<number, BoundSourceDisplay>;
  provider: ProviderChoice;
  swapperModel: HyperSwapModelChoice;
  likenessBoost: number;
  colorMatchStrength: number;
  occlusionProtect: boolean;
  restoreModel: RestoreModelChoice;
  restoreVisibility: number;
  codeformerWeight: number;
  currentTask: TaskItem | null;
  stageTab: 'canvas' | 'compare';

  setActiveSource: (src: BoundSourceDisplay | null) => void;
  addSourceAssets: (assets: MediaAsset[], append: boolean) => void;
  removeSourcePhotoAt: (idx: number) => void;
  applyIdentity: (identity: Identity) => void;
  setTargetAssetWithAutoBind: (asset: MediaAsset) => void;
  setActiveFaceIndex: (idx: number) => void;
  bindFace: (faceIdx: number, src: BoundSourceDisplay) => void;
  unbindFace: (faceIdx: number) => void;
  setProvider: (p: ProviderChoice) => void;
  setSwapperModel: (m: HyperSwapModelChoice) => void;
  setLikenessBoost: (v: number) => void;
  setColorMatchStrength: (v: number) => void;
  setOcclusionProtect: (v: boolean) => void;
  setRestoreModel: (m: RestoreModelChoice) => void;
  setRestoreVisibility: (v: number) => void;
  setCodeformerWeight: (w: number) => void;
  setCurrentTask: (task: TaskItem | null) => void;
  setStageTab: (tab: 'canvas' | 'compare') => void;
  inspectHistoricalTask: (task: TaskItem) => void;
  resetWorkspace: (clearSavedIdentitySelection: boolean) => void;
}

export const useFaceSwapStore = create<FaceSwapState>((set) => ({
  activeSource: null,
  targetAsset: null,
  activeFaceIndex: 0,
  bindings: {},
  provider: 'auto',
  swapperModel: 'auto',
  likenessBoost: 0.52,
  colorMatchStrength: 0.85,
  occlusionProtect: true,
  restoreModel: 'GPEN-BFR-512.onnx',
  restoreVisibility: 0.8,
  codeformerWeight: 0.8,
  currentTask: null,
  stageTab: 'canvas',

  setActiveSource: (src) =>
    set((state) => ({
      activeSource: src,
      bindings:
        src && state.targetAsset
          ? { ...state.bindings, [state.activeFaceIndex]: src }
          : state.bindings,
    })),

  addSourceAssets: (assets, append) =>
    set((state) => {
      if (assets.length === 0) return state;
      const baseIds =
        append && state.activeSource && !state.activeSource.identityId
          ? state.activeSource.sourceAssetIds ??
            (state.activeSource.sourceAssetId ? [state.activeSource.sourceAssetId] : [])
          : [];
      const baseUrls =
        append && state.activeSource && !state.activeSource.identityId
          ? state.activeSource.thumbUrls ?? [state.activeSource.thumbUrl]
          : [];

      const nextIds = [...baseIds];
      const nextUrls = [...baseUrls];
      for (const a of assets) {
        if (!nextIds.includes(a.id) && nextIds.length < 5) {
          nextIds.push(a.id);
          nextUrls.push(a.url);
        }
      }

      const first = assets[0];
      const baseLabel =
        append && state.activeSource && !state.activeSource.identityId
          ? state.activeSource.label.replace(/\s*\(\d+张\)$/, '')
          : first.filename.replace(/\.[^.]+$/, '');
      const displayLabel =
        nextIds.length > 1 ? `${baseLabel} (${nextIds.length}张)` : baseLabel;

      const updated: BoundSourceDisplay = {
        label: displayLabel,
        thumbUrl: nextUrls[0],
        thumbUrls: nextUrls,
        sourceAssetId: nextIds[0],
        sourceAssetIds: nextIds,
        sourceFaceIndex:
          append && state.activeSource
            ? state.activeSource.sourceFaceIndex
            : pickPrimaryFaceIndex(first.detected_faces),
      };

      return {
        activeSource: updated,
        bindings: state.targetAsset
          ? { ...state.bindings, [state.activeFaceIndex]: updated }
          : state.bindings,
      };
    }),

  removeSourcePhotoAt: (idx) =>
    set((state) => {
      const cur = state.activeSource;
      if (!cur || cur.identityId || !cur.sourceAssetIds) return state;
      const nextIds = cur.sourceAssetIds.filter((_, i) => i !== idx);
      const nextUrls = (cur.thumbUrls ?? [cur.thumbUrl]).filter((_, i) => i !== idx);
      if (nextIds.length === 0) {
        return { activeSource: null };
      }
      const cleanName = cur.label.replace(/\s*\(\d+张\)$/, '');
      const updated: BoundSourceDisplay = {
        ...cur,
        label: nextIds.length > 1 ? `${cleanName} (${nextIds.length}张)` : cleanName,
        thumbUrl: nextUrls[0],
        thumbUrls: nextUrls,
        sourceAssetId: nextIds[0],
        sourceAssetIds: nextIds,
      };
      return {
        activeSource: updated,
        bindings: state.targetAsset
          ? { ...state.bindings, [state.activeFaceIndex]: updated }
          : state.bindings,
      };
    }),

  applyIdentity: (identity) =>
    set((state) => {
      const count = identity.reference_urls?.length || 1;
      const src: BoundSourceDisplay = {
        label: count > 1 ? `${identity.name} (${count}张)` : identity.name,
        thumbUrl: identity.asset_url,
        thumbUrls: identity.reference_urls?.length
          ? identity.reference_urls
          : [identity.asset_url],
        identityId: identity.id,
        sourceFaceIndex: identity.face_index,
      };
      return {
        activeSource: src,
        bindings: state.targetAsset
          ? { ...state.bindings, [state.activeFaceIndex]: src }
          : state.bindings,
      };
    }),

  setTargetAssetWithAutoBind: (asset) =>
    set((state) => {
      const primaryIdx = pickPrimaryFaceIndex(asset.detected_faces);
      const initialBindings: Record<number, BoundSourceDisplay> = state.activeSource
        ? { [primaryIdx]: state.activeSource }
        : {};
      return {
        targetAsset: asset,
        activeFaceIndex: primaryIdx,
        stageTab: 'canvas',
        bindings: initialBindings,
      };
    }),

  setActiveFaceIndex: (idx) => set({ activeFaceIndex: idx }),

  bindFace: (faceIdx, src) =>
    set((state) => ({
      bindings: { ...state.bindings, [faceIdx]: src },
    })),

  unbindFace: (faceIdx) =>
    set((state) => {
      const next = { ...state.bindings };
      delete next[faceIdx];
      return { bindings: next };
    }),

  setProvider: (provider) => set({ provider }),
  setSwapperModel: (swapperModel) =>
    set({
      swapperModel,
      restoreVisibility:
        swapperModel === 'auto' || swapperModel === 'inswapper_128.onnx' ? 0.8 : 0.62,
    }),
  setLikenessBoost: (likenessBoost) => set({ likenessBoost }),
  setColorMatchStrength: (colorMatchStrength) => set({ colorMatchStrength }),
  setOcclusionProtect: (occlusionProtect) => set({ occlusionProtect }),
  setRestoreModel: (restoreModel) => set({ restoreModel }),
  setRestoreVisibility: (restoreVisibility) => set({ restoreVisibility }),
  setCodeformerWeight: (codeformerWeight) => set({ codeformerWeight }),
  setCurrentTask: (currentTask) => set({ currentTask }),
  setStageTab: (stageTab) => set({ stageTab }),

  inspectHistoricalTask: (task) =>
    set({
      currentTask: task,
      stageTab:
        task.result_url && task.output_json?.target_url ? 'compare' : 'canvas',
    }),

  resetWorkspace: (clearSavedIdentitySelection) =>
    set((state) => ({
      activeSource:
        !clearSavedIdentitySelection && state.activeSource?.identityId
          ? state.activeSource
          : null,
      targetAsset: null,
      activeFaceIndex: 0,
      bindings: {},
      currentTask: null,
      stageTab: 'canvas',
    })),
}));
