/** Asks GitHub for the latest release, compares versions, and downloads the installer. */
import { createHash } from "node:crypto";
import { createWriteStream } from "node:fs";
import { mkdir, readdir, rename, rm } from "node:fs/promises";
import { join } from "node:path";
import { Readable } from "node:stream";
import { pipeline } from "node:stream/promises";
import type { Release, UpdateCheck } from "../shared";

export type Fetch = (url: string, init?: RequestInit) => Promise<Response>;
export type Installer = { name: string; url: string; size: number; sha256: string | null };
export type Found = { check: UpdateCheck; installer: Installer | null };

const NOTES_LENGTH = 1500;
const CHECK_TIMEOUT_MS = 15_000;

/** Semantic versioning, https://semver.org. Null when the text is not a version. */
export function parseVersion(text: string): { numbers: number[]; pre: string[] } | null {
  const match = /^v?(\d+)\.(\d+)\.(\d+)(?:-([0-9A-Za-z.-]+))?(?:\+[0-9A-Za-z.-]+)?$/.exec(text.trim());
  if (!match) return null;
  return { numbers: match.slice(1, 4).map(Number), pre: match[4]?.split(".") ?? [] };
}

/** Above zero when `a` is newer than `b`. */
export function compareVersions(a: string, b: string): number {
  const [x, y] = [parseVersion(a), parseVersion(b)];
  if (!x || !y) throw new Error(`Not a version: ${x ? b : a}`);
  for (let i = 0; i < 3; i++) {
    if (x.numbers[i] !== y.numbers[i]) return x.numbers[i] - y.numbers[i];
  }
  // 1.1.0-beta comes before 1.1.0
  if (!x.pre.length || !y.pre.length) return y.pre.length - x.pre.length;
  for (let i = 0; i < Math.max(x.pre.length, y.pre.length); i++) {
    const [p, q] = [x.pre[i], y.pre[i]];
    if (p === q) continue;
    if (p === undefined) return -1;
    if (q === undefined) return 1;
    const [m, n] = [/^\d+$/.test(p), /^\d+$/.test(q)];
    if (m && n) return Number(p) - Number(q);
    if (m !== n) return m ? -1 : 1;
    return p < q ? -1 : 1;
  }
  return 0;
}

type Asset = { name?: string; browser_download_url?: string; size?: number; digest?: string | null };

/** The installer attached to a release. Anything that is not from the same repository is ignored. */
export function findInstaller(assets: Asset[], repo: string): Installer | null {
  const from = `https://github.com/${repo}/releases/download/`.toLowerCase();
  const programs = assets.filter(
    (a) => /^[\w. -]+\.exe$/i.test(a.name ?? "") && a.browser_download_url?.toLowerCase().startsWith(from),
  );
  const best = programs.find((a) => /setup|install/i.test(a.name!)) ?? programs[0];
  if (!best) return null;
  return {
    name: best.name!,
    url: best.browser_download_url!,
    size: best.size ?? 0,
    sha256: /^sha256:([0-9a-f]{64})$/i.exec(best.digest ?? "")?.[1].toLowerCase() ?? null,
  };
}

/** Release notes are Markdown. The page shows them as text, so the marks go. */
export function plainText(markdown: string): string {
  return markdown
    .replace(/\r/g, "")
    .replace(/<!--[\s\S]*?-->/g, "")
    .replace(/<\/?(?:div|span|p|br)\b[^>]*>/gi, "")
    .replace(/^(?:---+|\*\*\*+)$/gm, "")
    .replace(/!?\[([^\]]*)\]\([^)]*\)/g, "$1")
    .replace(/^#{1,6}\s+/gm, "")
    .replace(/^(\s*)[-*+]\s+/gm, "$1• ")
    .replace(/\*\*|__|`/g, "")
    .replace(/\n{3,}/g, "\n\n")
    .trim();
}

export async function checkForUpdate(repo: string, current: string, fetch: Fetch): Promise<Found> {
  const only = (status: Exclude<UpdateCheck["status"], "available">): Found => ({ check: { status }, installer: null });
  let reply: Response;
  let data: { tag_name?: string; published_at?: string; body?: string | null; html_url?: string; assets?: Asset[] };
  try {
    reply = await fetch(`https://api.github.com/repos/${repo}/releases/latest`, {
      headers: { Accept: "application/vnd.github+json", "User-Agent": "Dhad" },
      signal: AbortSignal.timeout(CHECK_TIMEOUT_MS),
    });
    if (reply.status === 404) return only("no_release");
    if (reply.status === 403 || reply.status === 429) return only("limited");
    if (!reply.ok) return only("failed");
  } catch {
    return only("offline");
  }
  try {
    data = await reply.json();
  } catch {
    return only("failed");
  }
  if (!data?.tag_name || !parseVersion(data.tag_name)) return only("failed");
  if (compareVersions(data.tag_name, current) <= 0) return only("current");

  const installer = findInstaller(data.assets ?? [], repo);
  const release: Release = {
    version: data.tag_name.trim().replace(/^v/, ""),
    date: data.published_at?.slice(0, 10) ?? "",
    notes: plainText(data.body ?? "").slice(0, NOTES_LENGTH),
    size: installer?.size ?? 0,
    installer: installer !== null,
  };
  return { check: { status: "available", release }, installer };
}

/** Resolves to the installer's path. It gets its final name only once it is complete and correct. */
export async function downloadInstaller(
  installer: Installer,
  folder: string,
  fetch: Fetch,
  onProgress: (part: number) => void,
  signal: AbortSignal,
): Promise<string> {
  await mkdir(folder, { recursive: true });
  // The folder holds nothing but earlier installers.
  for (const old of await readdir(folder)) await rm(join(folder, old), { force: true });
  const target = join(folder, installer.name);
  const partial = `${target}.part`;
  try {
    const reply = await fetch(installer.url, { signal });
    if (!reply.ok || !reply.body) throw new Error(`status ${reply.status}`);
    const total = installer.size || Number(reply.headers.get("content-length")) || 0;
    const hash = createHash("sha256");
    let done = 0;
    await pipeline(
      Readable.fromWeb(reply.body as Parameters<typeof Readable.fromWeb>[0]),
      async function* (source: AsyncIterable<Uint8Array>) {
        for await (const chunk of source) {
          hash.update(chunk);
          done += chunk.length;
          if (total) onProgress(Math.min(1, done / total));
          yield chunk;
        }
      },
      createWriteStream(partial),
      { signal },
    );
    if (total && done !== total) throw new Error("The download is incomplete");
    if (installer.sha256 && hash.digest("hex") !== installer.sha256) throw new Error("The download is damaged");
    await rename(partial, target);
    return target;
  } catch (error) {
    await rm(partial, { force: true });
    throw error;
  }
}
