export type NetworkMode = 'lan_only' | 'online';
export type LocalityType = 'local' | 'lan' | 'cloud';

export interface RuntimeSettings {
  network_mode: NetworkMode;
  lan_comfyui_url: string;
}

export interface ProviderInfo {
  name: string;
  display_name: string;
  locality: LocalityType;
  capabilities: string[];
  available: boolean;
  blocked_by_mode: boolean;
  reason: string;
  details: {
    endpoint?: string;
    online?: boolean;
    comfyui_version?: string;
    gpu_name?: string;
    vram_gb?: number;
    reactor_ready?: boolean;
    v2_pro_ready?: boolean;
    swap_models?: string[];
    face_restore_models?: string[];
  };
}

export interface ProvidersStatusResponse {
  network_mode: NetworkMode;
  lan_comfyui_url: string;
  providers: ProviderInfo[];
}

export interface BBoxNormalized {
  x: number;
  y: number;
  w: number;
  h: number;
}

export interface DetectedFace {
  id: string;
  face_index: number;
  bbox: BBoxNormalized;
  landmarks: number[][];
  det_score: number;
}

export interface MediaAsset {
  id: string;
  filename: string;
  kind: string;
  mime_type: string;
  width: number;
  height: number;
  size_bytes: number;
  sha256: string;
  url: string;
  detected_faces: DetectedFace[];
  created_at: string;
}

export interface Identity {
  id: string;
  name: string;
  description: string;
  primary_asset_id: string;
  asset_url: string;
  reference_asset_ids: string[];
  reference_urls: string[];
  face_index: number;
  face_bbox: BBoxNormalized | null;
  created_at: string;
}

export interface TaskItem {
  id: string;
  module: string;
  task_type: string;
  status: 'queued' | 'running' | 'succeeded' | 'failed' | 'canceled';
  progress: number;
  stage_message: string;
  network_mode: NetworkMode;
  provider_name: string;
  input_json: Record<string, unknown>;
  output_json: {
    target_asset_id?: string;
    target_url?: string;
    result_asset_id?: string;
    result_url?: string;
    width?: number;
    height?: number;
    mappings_count?: number;
    face_restore_model?: string;
    theme_id?: string;
    theme_title?: string;
    seed?: number;
    aspect_ratio?: 'cinema' | 'portrait';
    gender_style?: 'female' | 'male';
    subtitle_zh?: string;
    subtitle_en?: string;
  };
  result_asset_id: string | null;
  result_url: string | null;
  error_message: string | null;
  started_at: string | null;
  finished_at: string | null;
  created_at: string;
}

export type ProviderChoice = 'auto' | 'lan_comfyui' | 'local_mock';
export type HyperSwapModelChoice =
  | 'auto'
  | 'inswapper_128.onnx'
  | 'hyperswap_1a_256.onnx'
  | 'hyperswap_1c_256.onnx';
export type RestoreModelChoice =
  | 'GPEN-BFR-512.onnx'
  | 'codeformer-v0.1.0.pth'
  | 'GFPGANv1.4.pth'
  | 'none';

export interface FaceMappingItem {
  target_face_index: number;
  source_asset_id?: string;
  source_asset_ids?: string[];
  identity_id?: string;
  source_face_index?: number;
}

export interface FaceSwapJobCreateRequest {
  target_asset_id: string;
  mappings: FaceMappingItem[];
  provider: ProviderChoice;
  swapper_model?: HyperSwapModelChoice;
  likeness_boost?: number;
  color_match_strength?: number;
  occlusion_protect?: boolean;
  face_restore_model: RestoreModelChoice;
  face_restore_visibility: number;
  codeformer_weight: number;
}

export interface ModuleCatalogItem {
  id: string;
  name: string;
  stage: 'active' | 'planned' | 'migrating';
  badge: string;
  description: string;
}

export interface PrivacyPurgeResponse {
  deleted_tasks: number;
  deleted_assets: number;
  deleted_identities: number;
  remote_comfy_cleaned: boolean;
  remote_deleted_files: number;
}

export interface GalleryPresetItem {
  id: string;
  title: string;
  subtitle: string;
  role: 'source' | 'target';
  gender: string;
  tags: string[];
  width: number;
  height: number;
  license_label: string;
  preview_url: string;
}

export interface OnlineGalleryItem {
  id: string;
  title: string;
  thumb_url: string;
  download_url: string;
  fallback_url: string | null;
  width: number;
  height: number;
  creator: string;
  source: string;
  license_label: string;
}

export interface OnlineGallerySearchResponse {
  provider: string;
  query: string;
  translated_query: string;
  page: number;
  total: number;
  items: OnlineGalleryItem[];
}

export type GenderStyle = 'female' | 'male';
export type AspectChoice = 'cinema' | 'portrait';

export interface SubtitleLine {
  zh: string;
  en: string;
}

export interface UniverseTheme {
  id: string;
  title: string;
  subtitle: string;
  category: string;
  badge: string;
  accent: string;
  default_aspect: AspectChoice;
  sample_subtitles: SubtitleLine[];
}

export interface UniverseJobCreateRequest {
  theme_id: string;
  custom_prompt?: string;
  gender_style: GenderStyle;
  aspect_ratio: AspectChoice;
  identity_id?: string;
  source_asset_id?: string;
  source_asset_ids?: string[];
  cinema_letterbox: boolean;
  enable_subtitle: boolean;
  custom_subtitle_zh?: string;
  custom_subtitle_en?: string;
  likeness_boost?: number;
  seed?: number | null;
  provider?: ProviderChoice;
}
