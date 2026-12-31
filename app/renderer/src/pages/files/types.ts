import type { ProblemInfo } from "../../ui";

export type PatchState = "none" | "applied" | "outdated" | "changed" | "missing";

export interface ProjectSummary {
  id: number;
  name: string;
  folder: string;
  strings: number;
  done: number;
  exists: boolean;
}
export interface GameFile {
  id: number;
  path: string;
  options: { format: string; columns?: string[]; source?: number; target?: number };
  strings: number;
  done: number;
  errors: number;
  state: PatchState;
}
export interface Installed {
  path: string;
  kind: "text" | "font";
  state: PatchState;
}
export interface Project {
  id: number;
  name: string;
  folder: string;
  game_id: number;
  legacy: number;
  wrap: number;
  exists: boolean;
  files: GameFile[];
  installed: Installed[];
  backups: string;
}
export interface Found {
  path: string;
  strings: number;
  suggested: boolean;
  other_language: boolean;
}
export interface Estimate {
  engine: string;
  model: string;
  strings: number;
  words: number;
  characters: number;
  cached: number;
  repeated: number;
  to_translate: number;
  free: boolean;
  input_tokens: number;
  output_tokens: [number, number];
  cost_usd: [number, number] | null;
  price: [number, number] | null;
  calibrated: boolean;
}
export interface Job {
  project_id: number;
  status: "running" | "finished" | "stopped" | "failed";
  total: number;
  done: number;
  errors: number;
  seconds_left: number | null;
  problem: ProblemInfo | null;
  tokens: number;
  cost_usd: number | null;
}
export interface GameString {
  id: number;
  key: string;
  source: string;
  target: string;
  status: "new" | "translated" | "edited" | "error" | "excluded";
  error: ProblemInfo | null;
  speaker: string;
  tags: string[];
}
export interface FontFile {
  path: string;
  family: string;
  arabic: boolean;
  shapes: boolean;
  state: PatchState;
  error: ProblemInfo | null;
}
/** Install, restore and font replacement answer with one of these per file. */
export interface FileResult {
  path: string;
  error: ProblemInfo | null;
}

/** What every tab of a project gets. `act` runs a request, shows its failure and reloads. */
export interface TabProps {
  project: Project;
  busy: boolean;
  act: (action: () => Promise<void>) => Promise<void>;
}
