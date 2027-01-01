import { join } from "node:path";
import { app, BrowserWindow, ipcMain, Menu } from "electron";
import type { Method } from "../shared";
import { handleAbout } from "./about";
import { Backend } from "./backend";
import { handleDialogs } from "./dialogs";
import { Live } from "./live";

const TITLE_BAR_HEIGHT = 40;
// The app was called Taarib first. Its data stays in that folder, so nothing is lost by the new name.
if (!app.commandLine.hasSwitch("user-data-dir")) {
  app.setPath("userData", join(app.getPath("appData"), "taarib"));
}
app.setAppUserModelId("app.dhad.desktop"); // the taskbar groups by this. Same as appId in electron-builder.yml
let window: BrowserWindow | undefined;

function createWindow(): void {
  window = new BrowserWindow({
    width: 1180,
    height: 780,
    minWidth: 860,
    minHeight: 560,
    show: false,
    backgroundColor: "#161513",
    // Installed, the icon is part of Dhad.exe.
    icon: app.isPackaged ? undefined : join(app.getAppPath(), "build", "icon.ico"),
    titleBarStyle: "hidden",
    titleBarOverlay: { color: "#100f0d", symbolColor: "#f4f0ea", height: TITLE_BAR_HEIGHT },
    webPreferences: {
      preload: join(__dirname, "../preload/index.js"),
      sandbox: true,
      contextIsolation: true,
      nodeIntegration: false,
    },
  });
  // Overlays are windows too, and must not keep the app alive without this one.
  window.on("closed", () => {
    window = undefined;
    app.quit();
  });
  window.once("ready-to-show", () => window?.show());
  window.webContents.setWindowOpenHandler(() => ({ action: "deny" }));
  window.webContents.on("will-navigate", (event) => event.preventDefault());

  const devServer = process.env.ELECTRON_RENDERER_URL;
  if (devServer) void window.loadURL(devServer);
  else void window.loadFile(join(__dirname, "../renderer/index.html"));
}

// A second copy would open the same database, so focus the first one instead.
if (!app.requestSingleInstanceLock()) {
  app.quit();
} else {
  app.on("second-instance", () => {
    if (window?.isMinimized()) window.restore();
    window?.focus();
  });

  void app.whenReady().then(() => {
    if (app.isPackaged) Menu.setApplicationMenu(null);
    const backend = new Backend(
      app.isPackaged ? join(process.resourcesPath, "python") : join(app.getAppPath(), "backend"),
      app.getPath("userData"),
      app.isPackaged,
    );
    backend.start().catch((error) => console.error("[backend]", error));
    const live = new Live(backend, () => window);
    ipcMain.handle("api", async (_event, method: Method, path: string, body?: unknown) => {
      if (!path.startsWith("/api/")) throw new Error("Unknown path");
      const reply = await backend.request(method, path, body);
      if (path === "/api/settings" && reply.status === 200) live.settingsChanged(reply.data);
      if ((body as { auto_update?: boolean } | undefined)?.auto_update) void updates.look();
      return reply;
    });
    handleDialogs(() => window);
    const updates = handleAbout(() => window, async () => {
      const reply = await backend.request("GET", "/api/settings");
      return reply.status === 200 && (reply.data as { auto_update: boolean }).auto_update;
    });
    app.on("will-quit", () => {
      live.stop();
      backend.stop();
    });
    createWindow();
    void live.start();
    updates.start();
  });
  app.on("window-all-closed", () => app.quit());
}
