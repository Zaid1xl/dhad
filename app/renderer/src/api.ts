import type { Bridge, Language, LiveSettings, Method } from "../../shared";

declare global {
  interface Window {
    taarib: Bridge;
  }
}

export type { Language };
export type Provider = "free" | "offline" | "claude" | "openai" | "gemini" | "ollama";
export type Cloud = Exclude<Provider, "free" | "offline" | "ollama">;
export type Style = "novel" | "modern" | "colloquial";
export type Effort = "low" | "medium" | "high";

export interface Settings {
  ui_language: Language;
  provider: Provider;
  models: Record<Provider, string>;
  ollama_url: string;
  free_email: string;
  effort: Effort;
  /** Look for a new version in the background. */
  auto_update: boolean;
  /** Dollars per million tokens, [input, output], for models without a known price. */
  prices: Record<string, [number, number]>;
  live: LiveSettings;
  has_key: Record<Cloud, boolean>;
  offline: {
    status: "absent" | "downloading" | "ready";
    progress: number; // 0 to 1
    error: { code: string; message: string } | null;
  };
  /** The Ollama model being downloaded, or why the last download failed. */
  ollama_pull: {
    model: string;
    active: boolean;
    progress: number; // 0 to 1
    error: { code: string; message: string } | null;
  } | null;
}

export interface OllamaModel {
  name: string;
  gigabytes: number;
  installed: boolean;
  /** light: quick, for live translation. quality: for files. own: not one of the suggested models. */
  tier: "light" | "quality" | "own";
  best: boolean;
}
export interface OllamaState {
  local: boolean; // the address is this PC
  installed: boolean;
  installing: boolean;
  running: boolean;
  models: OllamaModel[];
}

/** An engine can translate once it has a model, and a key if it is a cloud one. */
export function isReady(settings: Settings, name: Provider = settings.provider): boolean {
  if (name === "free") return true;
  if (name === "offline") return settings.offline.status === "ready";
  return Boolean(settings.models[name]) && (name === "ollama" || settings.has_key[name]);
}

export interface GameDraft {
  name: string;
  style: Style;
  notes: string;
  tag_patterns: string[];
}
export interface Game extends GameDraft {
  id: number;
  terms?: number;
}

export interface TermDraft {
  source: string;
  target: string;
  kind: "character" | "place" | "item" | "term";
  gender: "" | "male" | "female";
  notes: string;
}
export interface Term extends TermDraft {
  id: number;
}

export interface LineResult {
  text: string;
  status: "translated" | "cached" | "skipped" | "error";
  id: number | null;
  missed_terms: string[];
  error: { code: string; message: string } | null;
  tags: string[];
}

export interface MemoryRow {
  id: number;
  game_id: number;
  source: string;
  target: string;
  speaker: string;
  model: string;
  edited: number;
  hits: number;
  tags: string[];
}

export interface Stats {
  lines: number;
  hits: number;
  edited: number;
  input_tokens: number;
  output_tokens: number;
  cost_usd: number;
  unpriced: number;
}

export const GENERAL_GAME = 1;

export class ApiError extends Error {
  constructor(
    readonly code: string,
    message: string,
  ) {
    super(message);
  }
}

export async function api<T>(method: Method, path: string, body?: unknown): Promise<T> {
  const { status, data } = await window.taarib.request(method, `/api${path}`, body);
  if (status < 400) return data as T;
  const detail = (data as { detail?: unknown } | null)?.detail;
  // FastAPI reports invalid fields as a list, our own errors as {code, message}.
  if (Array.isArray(detail)) throw new ApiError("invalid", detail.map((d) => d.msg).join(". "));
  const { code = "unknown", message = "" } = (detail ?? {}) as { code?: string; message?: string };
  throw new ApiError(code, message);
}
