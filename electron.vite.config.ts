import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import react from "@vitejs/plugin-react";
import { defineConfig } from "electron-vite";

// The version comes from package.json, and the release date is the day of the build, in local time.
const now = new Date();
const define = {
  __APP_VERSION__: JSON.stringify(JSON.parse(readFileSync("package.json", "utf8")).version),
  __BUILD_DATE__: JSON.stringify(
    [now.getFullYear(), now.getMonth() + 1, now.getDate()].map((n) => String(n).padStart(2, "0")).join("-"),
  ),
};

export default defineConfig({
  main: { define, build: { rollupOptions: { input: { index: resolve("app/main/index.ts") } } } },
  preload: { build: { rollupOptions: { input: { index: resolve("app/preload/index.ts"), overlay: resolve("app/preload/overlay.ts") } } } },
  renderer: {
    define,
    root: "app/renderer",
    build: { rollupOptions: { input: { index: resolve("app/renderer/index.html"), overlay: resolve("app/renderer/overlay.html") } } },
    plugins: [
      react(),
      {
        // Only the dev server needs inline scripts (React Fast Refresh).
        name: "strict-csp",
        apply: "build",
        transformIndexHtml: (html: string) =>
          html.replace("script-src 'self' 'unsafe-inline'", "script-src 'self'"),
      },
    ],
  },
});
