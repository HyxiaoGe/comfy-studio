import type {
  FaceSwapJobCreateRequest,
  GalleryPresetItem,
  Identity,
  MediaAsset,
  ModuleCatalogItem,
  OnlineGallerySearchResponse,
  PrivacyPurgeResponse,
  ProvidersStatusResponse,
  RuntimeSettings,
  TaskItem,
  UniverseJobCreateRequest,
  UniverseTheme,
} from './types';

async function requestJson<T>(url: string, init?: RequestInit): Promise<T> {
  const resp = await fetch(url, init);
  if (!resp.ok) {
    let message = `请求失败 (HTTP ${resp.status})`;
    try {
      const errBody = (await resp.json()) as { detail?: string };
      if (errBody?.detail) {
        message = errBody.detail;
      }
    } catch {
      // ignore non-json error body
    }
    throw new Error(message);
  }
  if (resp.status === 204) {
    return undefined as T;
  }
  return (await resp.json()) as T;
}

export const studioApi = {
  getModulesCatalog: () =>
    requestJson<{ modules: ModuleCatalogItem[] }>('/api/v1/modules'),

  getSettings: () =>
    requestJson<RuntimeSettings>('/api/v1/platform/settings'),

  patchSettings: (patch: Partial<RuntimeSettings>) =>
    requestJson<RuntimeSettings>('/api/v1/platform/settings', {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(patch),
    }),

  getProvidersStatus: () =>
    requestJson<ProvidersStatusResponse>('/api/v1/platform/providers/status'),

  uploadMedia: async (file: File, detectFaces = true): Promise<MediaAsset> => {
    const fd = new FormData();
    fd.append('file', file);
    fd.append('detect_faces', String(detectFaces));
    return requestJson<MediaAsset>('/api/v1/platform/media/upload', {
      method: 'POST',
      body: fd,
    });
  },

  redetectFaces: (assetId: string) =>
    requestJson<MediaAsset>(`/api/v1/platform/media/${assetId}/detect-faces`, {
      method: 'POST',
    }),

  listIdentities: () =>
    requestJson<Identity[]>('/api/v1/platform/identities'),

  createIdentity: (payload: {
    name: string;
    description?: string;
    primary_asset_id: string;
    additional_asset_ids?: string[];
    face_index?: number;
  }) =>
    requestJson<Identity>('/api/v1/platform/identities', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    }),

  deleteIdentity: (identityId: string) =>
    requestJson<void>(`/api/v1/platform/identities/${identityId}`, {
      method: 'DELETE',
    }),

  listTasks: (module?: string, limit = 30) => {
    const qs = new URLSearchParams();
    if (module) qs.set('module', module);
    qs.set('limit', String(limit));
    return requestJson<TaskItem[]>(`/api/v1/platform/tasks?${qs.toString()}`);
  },

  getTask: (taskId: string) =>
    requestJson<TaskItem>(`/api/v1/platform/tasks/${taskId}`),

  deleteTask: (taskId: string) =>
    requestJson<void>(`/api/v1/platform/tasks/${taskId}`, {
      method: 'DELETE',
    }),

  purgeWorkspaceTraces: (includeIdentities: boolean) =>
    requestJson<PrivacyPurgeResponse>('/api/v1/platform/privacy/purge', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ include_identities: includeIdentities }),
    }),

  listGalleryPresets: () =>
    requestJson<GalleryPresetItem[]>('/api/v1/platform/gallery/presets'),

  importGalleryPreset: (presetId: string) =>
    requestJson<MediaAsset>('/api/v1/platform/gallery/import-preset', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ preset_id: presetId }),
    }),

  searchOnlineGallery: (
    query: string,
    page = 1,
    category: 'celeb' | 'scene' = 'celeb',
  ) => {
    const qs = new URLSearchParams({
      q: query,
      page: String(page),
      category,
    });
    return requestJson<OnlineGallerySearchResponse>(
      `/api/v1/platform/gallery/online/search?${qs.toString()}`,
    );
  },

  importOnlineGalleryImage: (payload: {
    image_url: string;
    fallback_url?: string | null;
    title: string;
  }) =>
    requestJson<MediaAsset>('/api/v1/platform/gallery/online/import', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    }),

  submitFaceSwapJob: (payload: FaceSwapJobCreateRequest) =>
    requestJson<TaskItem>('/api/v1/modules/face-swap/jobs', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    }),

  listUniverseThemes: () =>
    requestJson<UniverseTheme[]>('/api/v1/modules/universe/themes'),

  submitUniverseJob: (payload: UniverseJobCreateRequest) =>
    requestJson<TaskItem>('/api/v1/modules/universe/jobs', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    }),
};

export function subscribeTaskSSE(
  taskId: string,
  onUpdate: (task: TaskItem) => void,
  onError?: () => void,
): () => void {
  const es = new EventSource(`/api/v1/platform/tasks/${taskId}/events`);
  es.onmessage = (evt) => {
    try {
      const parsed = JSON.parse(evt.data) as TaskItem;
      onUpdate(parsed);
      if (
        parsed.status === 'succeeded' ||
        parsed.status === 'failed' ||
        parsed.status === 'canceled'
      ) {
        es.close();
      }
    } catch {
      // ignore malformed frame
    }
  };
  es.onerror = () => {
    es.close();
    onError?.();
  };
  return () => es.close();
}
