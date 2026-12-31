import { contextBridge, ipcRenderer } from "electron";
import type { OverlayBridge } from "../shared";

// Overlay pages show game text and nothing else, so they get no access to the service.
const bridge: OverlayBridge = {
  onMessage: (listener) => void ipcRenderer.on("overlay", (_event, message) => listener(message)),
  ready: () => ipcRenderer.send("overlay:ready"),
  done: (region) => ipcRenderer.send("overlay:done", region),
};
contextBridge.exposeInMainWorld("overlay", bridge);
