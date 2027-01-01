import { join } from "node:path";
import { app, type BrowserWindow, dialog, ipcMain, type OpenDialogOptions, shell } from "electron";

const TEXT = ["json", "jsonc", "archive", "csv", "tsv", "xml", "resx", "ini", "cfg", "properties", "lang", "txt", "po", "pot", "srt", "vtt", "locres"];

const PICK: Record<string, OpenDialogOptions> = {
  folder: { properties: ["openDirectory"] },
  file: { properties: ["openFile"], filters: [{ name: "Game text", extensions: TEXT }] },
  font: { properties: ["openFile"], filters: [{ name: "Fonts", extensions: ["ttf", "otf"] }] },
};

export function handleDialogs(owner: () => BrowserWindow | undefined): void {
  ipcMain.handle("dialog:pick", async (_event, kind: string) => {
    const window = owner();
    if (!window || !Object.hasOwn(PICK, kind)) return null;
    const { filePaths } = await dialog.showOpenDialog(window, PICK[kind]);
    return filePaths[0] ?? null;
  });
  ipcMain.handle("dialog:zip", async (_event, name: string) => {
    const window = owner();
    if (!window) return null;
    const safe = String(name).replace(/[<>:"/\\|?*]/g, "").trim() || "Arabic";
    const { filePath } = await dialog.showSaveDialog(window, {
      defaultPath: join(app.getPath("documents"), `${safe}.zip`),
      filters: [{ name: "Zip", extensions: ["zip"] }],
    });
    if (!filePath) return null;
    return filePath.toLowerCase().endsWith(".zip") ? filePath : `${filePath}.zip`;
  });
  ipcMain.on("reveal", (_event, path: string) => shell.showItemInFolder(String(path)));
}
