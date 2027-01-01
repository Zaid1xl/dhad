import { join } from "node:path";
import { app, type BrowserWindow, ipcMain, net, shell } from "electron";
import { GITHUB_REPO, hasRepo, LINKS, type Link } from "../app-links";
import type { DownloadState, UpdateCheck } from "../shared";
import { UpdateWatch } from "./update-watch";
import { checkForUpdate, downloadInstaller, type Installer } from "./updates";

const PROGRESS_STEP = 0.005; // the page needs no more than 200 updates

/** Links, the data folder and updates. The page names what it wants; every address stays here.
 * autoUpdate: the user's setting. Returns the watch, which waits to be started. */
export function handleAbout(page: () => BrowserWindow | undefined, autoUpdate: () => Promise<boolean>): UpdateWatch {
  let installer: Installer | null = null;
  let ready: string | null = null;
  let running: AbortController | null = null;
  // Electron's own network code, so the system's proxy settings apply.
  const fetch = (url: string, init?: RequestInit) => net.fetch(url, init);
  const report = (state: DownloadState) => page()?.webContents.send("update:progress", state);

  ipcMain.on("link", (_event, name: Link) => {
    if (Object.hasOwn(LINKS, name)) void shell.openExternal(LINKS[name]);
  });
  ipcMain.on("data-folder", () => void shell.openPath(app.getPath("userData")));

  const check = async (): Promise<UpdateCheck> => {
    if (!hasRepo()) return { status: "not_set_up" };
    const found = await checkForUpdate(GITHUB_REPO, __APP_VERSION__, fetch);
    // Only another release replaces the file: not a check without internet, nor one during a download.
    if (found.check.status === "available" && !running && found.installer?.url !== installer?.url) {
      installer = found.installer;
      ready = null;
      report({ status: "idle", progress: 0 });
    }
    return found.check;
  };
  const watch = new UpdateWatch(check, autoUpdate, (notice) => page()?.webContents.send("update:notice", notice));
  ipcMain.handle("update:check", async () => {
    const found = await check();
    watch.found(found);
    return found;
  });
  ipcMain.handle("update:notice", () => watch.current());
  ipcMain.on("update:later", () => watch.later());
  ipcMain.on("update:download", async () => {
    if (running) return;
    if (!installer) return void shell.openExternal(`https://github.com/${GITHUB_REPO}/releases/latest`);
    running = new AbortController();
    const { signal } = running;
    let shown = 0;
    report({ status: "downloading", progress: 0 });
    try {
      ready = await downloadInstaller(installer, join(app.getPath("userData"), "updates"), fetch, (progress) => {
        if (progress - shown < PROGRESS_STEP) return;
        shown = progress;
        report({ status: "downloading", progress });
      }, signal);
      report({ status: "ready", progress: 1 });
    } catch (error) {
      if (!signal.aborted) console.error("[update]", error);
      report({ status: signal.aborted ? "idle" : "failed", progress: 0 });
    } finally {
      running = null;
    }
  });
  ipcMain.on("update:cancel", () => running?.abort());
  ipcMain.on("update:install", async () => {
    // The installer replaces this app's files, so make room for it.
    if (ready && !(await shell.openPath(ready))) app.quit();
    else report({ status: "failed", progress: 0 });
  });
  app.on("will-quit", () => {
    watch.stop();
    running?.abort();
  });
  return watch;
}
