import type { Link } from "./app-links";

export type Method = "GET" | "POST" | "PUT" | "PATCH" | "DELETE";
export type Reply = { status: number; data: unknown };
export type Language = "ar" | "en";
export type Rect = [x: number, y: number, width: number, height: number];
export type ProblemInfo = { code: string; message: string };

export const HOTKEYS = ["toggle", "pause", "force", "snapshot", "region"] as const;
export type Hotkey = (typeof HOTKEYS)[number];

/** region: the subtitle box. full: every text in the window. */
export type LiveMode = "region" | "full";

export interface LiveSettings {
  mode: LiveMode;
  game_id: number;
  context: boolean;
  font: string;
  size: number;
  opacity: number;
  position: "over" | "above" | "below";
  hotkeys: Record<Hotkey, string>;
}

export interface LiveState {
  running: boolean;
  paused: boolean;
  window: { hwnd: number; title: string } | null;
  region: Rect | null;
  mode: LiveMode;
  context: { text: string; arabic: string }[];
  problem: ProblemInfo | null;
  /** Hotkeys Windows refused, usually because another program holds them. */
  taken: Hotkey[];
}

export interface Release {
  version: string;
  date: string; // 2026-12-31
  notes: string;
  size: number; // bytes, 0 when unknown
  /** False when nothing is attached to download, so the release page opens instead. */
  installer: boolean;
}
export type UpdateCheck =
  | { status: "available"; release: Release }
  | { status: "current" | "not_set_up" | "no_release" | "offline" | "limited" | "failed" };
/** A newer version that was found, by itself or by the user. */
export interface UpdateNotice {
  release: Release;
  /** When it was found. */
  at: string;
  /** The user chose Later, so only the dot on About stays. */
  dismissed: boolean;
}
export interface DownloadState {
  status: "idle" | "downloading" | "ready" | "failed";
  progress: number; // 0 to 1
}

/** What the preload script exposes to the main page. */
export interface Bridge {
  request(method: Method, path: string, body?: unknown): Promise<Reply>;
  liveState(): Promise<LiveState>;
  onLiveState(listener: (state: LiveState) => void): () => void;
  /** Opens the drag-to-draw screen over a window. */
  pickRegion(hwnd: number): Promise<ProblemInfo | null>;
  /** Windows' own dialogs. Null when the user cancels. */
  pick(kind: "folder" | "file" | "font"): Promise<string | null>;
  saveZip(name: string): Promise<string | null>;
  /** Shows a file in Explorer. */
  reveal(path: string): void;
  /** Opens one of the addresses in app-links.ts in the browser. */
  openLink(name: Link): void;
  openDataFolder(): void;
  checkUpdate(): Promise<UpdateCheck>;
  updateNotice(): Promise<UpdateNotice | null>;
  onUpdateNotice(listener: (notice: UpdateNotice) => void): () => void;
  updateLater(): void;
  /** Downloads the installer found by the last check, or opens its page if there is none. */
  downloadUpdate(): void;
  cancelUpdate(): void;
  /** Starts the downloaded installer and closes the app. */
  installUpdate(): void;
  onUpdateProgress(listener: (state: DownloadState) => void): () => void;
  /** Hotkeys are off while the user is typing a new one. */
  holdHotkeys(hold: boolean): void;
}

export interface Block {
  text: string;
  box: Rect;
  line_height: number;
  back: string;
  ink: string;
}
/** A translated text in full screen mode. */
export interface Label {
  id: number;
  text: string;
  source: string;
  box: Rect;
  line_height: number;
}
export interface BlockResult {
  text: string;
  status: "translated" | "cached" | "skipped" | "error";
  error: ProblemInfo | null;
}

/** Sent to the overlay pages. Boxes are fractions of the game picture. */
export type OverlayMessage =
  | { type: "look"; look: LiveSettings; language: Language }
  | { type: "line"; text: string; source: string; box: Rect; error: string | null }
  | { type: "labels"; labels: Label[]; error: string | null }
  | { type: "clear" }
  | { type: "busy"; on: boolean }
  | { type: "region"; image: string; region: Rect }
  | { type: "blocks"; blocks: Block[] }
  | { type: "results"; results: BlockResult[] }
  | { type: "failed"; code: string };

export interface OverlayBridge {
  onMessage(listener: (message: OverlayMessage) => void): void;
  ready(): void;
  /** Region screen: the box the user drew, or null for cancel. Snapshot screen: null to close. */
  done(region: Rect | null): void;
}
