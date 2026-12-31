import { join } from "node:path";
import { BrowserWindow, ipcMain, screen } from "electron";
import type { OverlayMessage, Rect } from "../shared";

type Page = "live" | "snapshot" | "region";

/**
 * A transparent window that sits exactly over a game.
 *
 * live: clicks pass through to the game. snapshot: takes the mouse but never the focus, so the game
 * keeps running. region: a normal focused window, because the user draws on it.
 */
export class Overlay {
  private readonly window: BrowserWindow;
  private waiting: OverlayMessage[] | null = []; // held until the page can listen
  private rect = "";

  constructor(page: Page, onDone?: (region: Rect | null) => void) {
    this.window = new BrowserWindow({
      show: false,
      frame: false,
      transparent: true,
      backgroundColor: "#00000000",
      hasShadow: false,
      thickFrame: false,
      resizable: false,
      skipTaskbar: true,
      focusable: page === "region",
      webPreferences: {
        preload: join(__dirname, "../preload/overlay.js"),
        sandbox: true,
        contextIsolation: true,
        nodeIntegration: false,
        backgroundThrottling: false,
      },
    });
    this.window.setAlwaysOnTop(true, "screen-saver");
    if (page === "live") this.window.setIgnoreMouseEvents(true); // WS_EX_TRANSPARENT

    const contents = this.window.webContents;
    contents.setWindowOpenHandler(() => ({ action: "deny" }));
    contents.on("will-navigate", (event) => event.preventDefault());
    const ready = (event: Electron.IpcMainEvent) => {
      if (event.sender !== contents) return;
      for (const message of this.waiting ?? []) contents.send("overlay", message);
      this.waiting = null;
    };
    const done = (event: Electron.IpcMainEvent, region: Rect | null) => {
      if (event.sender === contents) onDone?.(region);
    };
    ipcMain.on("overlay:ready", ready);
    ipcMain.on("overlay:done", done);
    this.window.on("closed", () => {
      ipcMain.off("overlay:ready", ready);
      ipcMain.off("overlay:done", done);
    });

    const devServer = process.env.ELECTRON_RENDERER_URL;
    if (devServer) void this.window.loadURL(`${devServer}/overlay.html#${page}`);
    else void this.window.loadFile(join(__dirname, "../renderer/overlay.html"), { hash: page });
  }

  send(message: OverlayMessage): void {
    if (this.waiting) this.waiting.push(message);
    else if (!this.window.isDestroyed()) this.window.webContents.send("overlay", message);
  }

  /** `rect` is in real pixels, as Windows reports it. Electron works in scaled ones. */
  place(rect: Rect): void {
    if (this.rect === rect.join()) return;
    this.rect = rect.join();
    const [x, y, width, height] = rect;
    const bounds = screen.screenToDipRect(null, { x, y, width, height });
    this.window.setBounds(bounds);
    // Crossing to a display with another scale resizes the window once more. Set it again.
    this.window.setBounds(bounds);
  }

  show(visible = true): void {
    if (visible === this.window.isVisible()) return;
    if (!visible) this.window.hide();
    else if (this.window.isFocusable()) this.window.show();
    else this.window.showInactive();
  }

  close(): void {
    if (!this.window.isDestroyed()) this.window.destroy();
  }
}
