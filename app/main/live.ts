import { type BrowserWindow, globalShortcut, ipcMain, screen } from "electron";
import {
  type Block,
  type BlockResult,
  HOTKEYS,
  type Hotkey,
  type Language,
  type LiveSettings,
  type LiveState,
  type OverlayMessage,
  type ProblemInfo,
  type Rect,
  type Reply,
} from "../shared";
import type { Backend } from "./backend";
import { Overlay } from "./overlay";

type Settings = { ui_language: Language; live: LiveSettings };
type Event =
  | ({ type: "state" } & Omit<LiveState, "taken">)
  | { type: "place"; rect: Rect | null; visible: boolean }
  | { type: "ping" }
  | Extract<OverlayMessage, { type: "line" | "labels" | "clear" | "busy" }>;
type Picture = { hwnd: number; rect: Rect; region: Rect; image: string };
type Snapshot = { rect: Rect; blocks: Block[] };

const FAILURE_SECONDS = 4;
const REPEAT_MS = 300;

const problemOf = (reply: Reply): ProblemInfo | null => {
  if (reply.status < 400) return null;
  const detail = (reply.data as { detail?: ProblemInfo } | null)?.detail;
  return { code: detail?.code ?? "unknown", message: detail?.message ?? "" };
};

/** Joins the service, which watches the game, with the overlays and the global hotkeys. */
export class Live {
  private settings?: Settings;
  private state: Omit<LiveState, "taken"> = {
    running: false, paused: false, window: null, region: null, mode: "region", context: [], problem: null,
  };
  private taken: Hotkey[] = [];
  private readonly bound = new Map<string, Hotkey | "close">();
  private lastPress = { name: "", at: 0 };
  private held = false;

  private overlay?: Overlay;
  private snapshot?: { overlay?: Overlay; timer?: NodeJS.Timeout };
  private region?: { overlay: Overlay; finish: (problem: ProblemInfo | null) => void };
  private visible = false;

  constructor(
    private readonly backend: Backend,
    private readonly page: () => BrowserWindow | undefined,
  ) {
    ipcMain.handle("live:state", () => this.view());
    ipcMain.handle("live:region", (_event, hwnd: number) => this.pickRegion(hwnd));
    ipcMain.on("live:hold-hotkeys", (_event, hold: boolean) => {
      this.held = hold;
      this.bindHotkeys();
    });
  }

  async start(): Promise<void> {
    const reply = await this.backend.request("GET", "/api/settings");
    if (reply.status === 200) this.settingsChanged(reply.data);
    void this.backend.follow("/api/live/events", (event) => this.receive(event as Event), () => {
      // The service stopped. When it is back it knows nothing of the old run.
      this.receive({ type: "state", ...this.state, running: false, paused: false, context: [] });
    });
  }

  stop(): void {
    globalShortcut.unregisterAll();
    this.overlay?.close();
    this.closeSnapshot();
    this.region?.overlay.close();
  }

  settingsChanged(data: unknown): void {
    this.settings = data as Settings;
    this.bindHotkeys();
    this.overlay?.send(this.look());
  }

  private look(): OverlayMessage {
    return { type: "look", look: this.settings!.live, language: this.settings!.ui_language };
  }

  private view(): LiveState {
    return { ...this.state, taken: this.taken };
  }

  private publish(): void {
    this.page()?.webContents.send("live:state", this.view());
  }

  private receive(event: Event): void {
    if (event.type === "ping") return;
    if (event.type === "state") {
      const { type: _, ...state } = event;
      this.state = state;
      if (state.running && !this.overlay && this.settings) {
        this.overlay = new Overlay("live");
        this.overlay.send(this.look());
      } else if (!state.running && this.overlay) {
        this.overlay.close();
        this.overlay = undefined;
      }
      this.bindHotkeys();
      this.publish();
    } else if (event.type === "place") {
      if (event.rect) this.overlay?.place(event.rect);
      this.visible = event.visible;
      this.showLive();
    } else {
      this.overlay?.send(event);
    }
  }

  private showLive(): void {
    this.overlay?.show(this.visible && !this.snapshot && !this.region);
  }

  // Hotkeys

  private bindHotkeys(): void {
    if (!this.settings) return;
    const wanted = new Map<string, Hotkey | "close">();
    const failed: Hotkey[] = [];
    if (!this.held) {
      for (const name of HOTKEYS) {
        const keys = this.settings.live.hotkeys[name];
        // Keys that would do nothing now stay free for the game and other programs.
        const useful = this.state.running || (name !== "pause" && name !== "force");
        if (!keys || !useful) continue;
        if (wanted.has(keys)) failed.push(name);
        else wanted.set(keys, name);
      }
      if (this.snapshot) wanted.set("Escape", "close");
    }

    // Touch only what changed. Windows fires a hotkey again when it is registered anew while its
    // keys are still down, so replacing Alt+T from its own handler would never stop.
    for (const [keys, name] of this.bound) {
      if (wanted.get(keys) === name) continue;
      globalShortcut.unregister(keys);
      this.bound.delete(keys);
    }
    for (const [keys, name] of wanted) {
      if (this.bound.has(keys)) continue;
      let ok = false;
      try {
        ok = globalShortcut.register(keys, () => this.pressed(name));
      } catch {
        // Not a key combination Electron knows.
      }
      if (ok) this.bound.set(keys, name);
      else if (name !== "close") failed.push(name);
    }
    if (this.held || failed.join() === this.taken.join()) return;
    this.taken = failed;
    this.publish();
  }

  /** Holding the keys down repeats the hotkey. That is still one press. */
  private pressed(name: Hotkey | "close"): void {
    const now = Date.now();
    const repeat = name === this.lastPress.name && now - this.lastPress.at < REPEAT_MS;
    this.lastPress = { name, at: now };
    if (!repeat) void this.press(name);
  }

  private async press(name: Hotkey | "close"): Promise<void> {
    if (name === "close") return this.closeSnapshot();
    if (name === "snapshot") return this.snapshot ? this.closeSnapshot() : this.openSnapshot();
    if (name === "region") {
      const problem = await this.pickRegion();
      if (problem) this.flash(problem.code);
      return;
    }
    const problem = problemOf(await this.backend.request("POST", `/api/live/${name}`));
    if (problem) this.flash(problem.code);
  }

  // Region

  /** Resolves when the user has drawn a box or cancelled. */
  private async pickRegion(hwnd?: number): Promise<ProblemInfo | null> {
    if (this.region) return null;
    const query = hwnd ? `?hwnd=${Number(hwnd)}` : "";
    const reply = await this.backend.request("GET", `/api/live/picture${query}`);
    const problem = problemOf(reply);
    if (problem || this.region || !this.settings) return problem;
    const picture = reply.data as Picture;

    return new Promise((resolve) => {
      const overlay = new Overlay("region", async (region) => {
        this.region?.finish(
          region &&
            problemOf(
              await this.backend.request("PUT", "/api/live/region", { hwnd: picture.hwnd, region }),
            ),
        );
      });
      this.region = {
        overlay,
        finish: (result) => {
          this.region = undefined;
          overlay.close();
          this.showLive();
          resolve(result);
        },
      };
      this.showLive();
      overlay.send(this.look());
      overlay.send({ type: "region", image: picture.image, region: picture.region });
      overlay.place(picture.rect);
      overlay.show();
    });
  }

  // Snapshot

  private async openSnapshot(): Promise<void> {
    const mine: NonNullable<Live["snapshot"]> = {};
    this.snapshot = mine;
    this.bindHotkeys();
    const reply = await this.backend.request("POST", "/api/live/snapshot");
    if (this.snapshot !== mine) return; // closed while reading
    const problem = problemOf(reply);
    if (problem) {
      this.closeSnapshot();
      return this.flash(problem.code);
    }
    const { rect, blocks } = reply.data as Snapshot;
    if (!blocks.length) {
      this.closeSnapshot();
      return this.flash("no_text");
    }
    mine.overlay = new Overlay("snapshot", () => this.closeSnapshot());
    mine.overlay.send(this.look());
    mine.overlay.send({ type: "blocks", blocks });
    mine.overlay.place(rect);
    this.showLive();
    mine.overlay.show();

    const translated = await this.backend.request("POST", "/api/translate", {
      game_id: this.settings!.live.game_id,
      lines: blocks.map(({ text }) => ({ text })),
    });
    if (this.snapshot !== mine) return;
    const failure = problemOf(translated);
    if (failure) mine.overlay.send({ type: "failed", code: failure.code });
    else mine.overlay.send({ type: "results", results: translated.data as BlockResult[] });
  }

  private closeSnapshot(): void {
    if (!this.snapshot) return;
    clearTimeout(this.snapshot.timer);
    this.snapshot.overlay?.close();
    this.snapshot = undefined;
    this.bindHotkeys();
    this.showLive();
  }

  /** A hotkey failed while the user is in a game, so say why on top of it, briefly. */
  private flash(code: string): void {
    if (this.snapshot || !this.settings) return;
    const { bounds } = screen.getDisplayNearestPoint(screen.getCursorScreenPoint());
    const area = screen.dipToScreenRect(null, bounds);
    const overlay = new Overlay("snapshot", () => this.closeSnapshot());
    const timer = setTimeout(() => this.closeSnapshot(), FAILURE_SECONDS * 1000);
    this.snapshot = { overlay, timer };
    overlay.send(this.look());
    overlay.send({ type: "failed", code });
    overlay.place([area.x, area.y, area.width, area.height]);
    overlay.show();
    this.bindHotkeys();
  }
}
