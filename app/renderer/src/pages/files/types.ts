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
  // pak: added beside the archives of an Unreal game. unity: a file of a Unity game with new fonts in it
  kind: "text" | "font" | "pak" | "unity";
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
  has_key: boolean; // for encrypted Unreal archives
  files: GameFile[];
  installed: Installed[];
  /** Fonts in Unreal archives that got Arabic letters when the translation was installed, or could not. */
  pak_fonts: { added: string[]; failed: string[] };
  backups: string;
}
export interface Found {
  path: string;
  strings: number;
  suggested: boolean;
  other_language: boolean;
}
/** Why text may be out of reach. See `scan` in scan.py. */
export interface Notice {
  code: "encrypted" | "key" | "compressed" | "packed" | "signed";
  engine?: "unity" | "unreal";
  files: string[];
}
export interface Scan {
  files: Found[];
  notices: Notice[];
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
  path: string; // for a font inside a Unity file: "file|key"
  name: string;
  /** file: a font file, or a Unity file that is too large to look into. The others are inside Unity files. */
  kind: "file" | "font" | "tmp_dynamic" | "tmp_static";
  linked: string[]; // fonts that can only be replaced together with this one
  suggested: boolean;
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
