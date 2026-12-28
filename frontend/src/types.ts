export interface Dataset {
  dataset_id: string; dataset_name: string; source_repository: string; version: string;
  doi: string | null; licence: string; citation: string; modalities: string[];
  participant_count: number | null; session_count: number | null; source_uri: string;
  ingestion_status: string; metadata: Record<string, unknown>;
  files?: {path: string; participant: string; session: string; modality: string}[];
}
export interface Session { session_id: string; session_number: number; origin: string; acquisition_protocol: string | null }
export interface Participant {
  participant_id: string; source_participant_id: string; cohort_id: string;
  origin: string; sessions: Session[]; modalities: string[];
}
export interface Region {
  region_id: string; canonical_name: string; hemisphere: 'L' | 'R'; network: string;
  parent_region_id: string; coordinates: [number,number,number] | null;
  coordinate_space: string | null; atlas_version: string;
}
export interface Config {
  seed: number; participants: number; sessions: number; regions: number;
  time_steps: number; structural_density: number; process_noise: number;
}
export interface World {
  world_id: string; generator_version: string; config: Config; region_ids: string[];
  graph_seed: number; latent_dynamics_seed: number; created_at: string;
  participants: Participant[]; descriptors: {participant_seed: number|null; spectral_radii: (number|null)[]}[];
}
export interface Matrix { values: number[][]; region_ids: string[]; visibility: string }
export const defaultConfig: Config = {seed:42,participants:4,sessions:3,regions:16,time_steps:160,structural_density:0.25,process_noise:0.12}
export async function api<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch('/api'+path, init)
  if (!response.ok) throw new Error('Request failed ('+response.status+'): '+await response.text())
  return response.json() as Promise<T>
}

