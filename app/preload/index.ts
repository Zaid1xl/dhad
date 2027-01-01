import { contextBridge, ipcRenderer } from "electron";
import type { Bridge, DownloadState, LiveState, UpdateNotice } from "../shared";

const bridge: Bridge = {
  request: (method, path, body) => ipcRenderer.invoke("api", method, path, body),
  liveState: () => ipcRenderer.invoke("live:state"),
  onLiveState: (listener) => {
    const relay = (_event: unknown, state: LiveState) => listener(state);
    ipcRenderer.on("live:state", relay);
    return () => ipcRenderer.off("live:state", relay);
  },
  pickRegion: (hwnd) => ipcRenderer.invoke("live:region", hwnd),
  pick: (kind) => ipcRenderer.invoke("dialog:pick", kind),
  saveZip: (name) => ipcRenderer.invoke("dialog:zip", name),
  reveal: (path) => ipcRenderer.send("reveal", path),
  openLink: (name) => ipcRenderer.send("link", name),
  openDataFolder: () => ipcRenderer.send("data-folder"),
  checkUpdate: () => ipcRenderer.invoke("update:check"),
  updateNotice: () => ipcRenderer.invoke("update:notice"),
  onUpdateNotice: (listener) => {
    const relay = (_event: unknown, notice: UpdateNotice) => listener(notice);
    ipcRenderer.on("update:notice", relay);
    return () => ipcRenderer.off("update:notice", relay);
  },
  updateLater: () => ipcRenderer.send("update:later"),
  downloadUpdate: () => ipcRenderer.send("update:download"),
  cancelUpdate: () => ipcRenderer.send("update:cancel"),
  installUpdate: () => ipcRenderer.send("update:install"),
  onUpdateProgress: (listener) => {
    const relay = (_event: unknown, state: DownloadState) => listener(state);
    ipcRenderer.on("update:progress", relay);
    return () => ipcRenderer.off("update:progress", relay);
  },
  holdHotkeys: (hold) => ipcRenderer.send("live:hold-hotkeys", hold),
};
contextBridge.exposeInMainWorld("taarib", bridge);
