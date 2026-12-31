import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { mkdtemp, readdir, readFile, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { test } from "node:test";
import { GITHUB_REPO, hasRepo, LINKS } from "../app-links.ts";
import { checkForUpdate, compareVersions, downloadInstaller, findInstaller, parseVersion, plainText } from "./updates.ts";

const REPO = "someone/dhad";
const asset = (name: string, extra = {}) => ({
  name,
  size: 5,
  browser_download_url: `https://github.com/${REPO}/releases/download/v1.2.0/${name}`,
  ...extra,
});
const release = (extra = {}) => ({
  tag_name: "v1.2.0",
  published_at: "2027-01-15T10:00:00Z",
  body: "New things",
  html_url: `https://github.com/${REPO}/releases/tag/v1.2.0`,
  assets: [asset("Dhad-Setup-1.2.0.exe")],
  ...extra,
});
const answers = (body: unknown, status = 200) => async () => new Response(JSON.stringify(body), { status });
const status = async (fetch: () => Promise<Response>, current = "1.1.0") =>
  (await checkForUpdate(REPO, current, fetch)).check.status;

test("versions are compared by number, not as text", () => {
  const ordered = ["0.9.9", "1.0.0-alpha", "1.0.0-alpha.1", "1.0.0-alpha.beta", "1.0.0-beta.2", "1.0.0-beta.11",
    "1.0.0-rc.1", "1.0.0", "1.0.1", "1.2.0", "1.10.0", "2.0.0"];
  for (let i = 1; i < ordered.length; i++) {
    assert.ok(compareVersions(ordered[i], ordered[i - 1]) > 0, `${ordered[i]} > ${ordered[i - 1]}`);
    assert.ok(compareVersions(ordered[i - 1], ordered[i]) < 0);
  }
  assert.equal(compareVersions("v1.1.0", "1.1.0+build.5"), 0);
  assert.equal(parseVersion("1.1"), null);
  assert.equal(parseVersion("latest"), null);
  assert.throws(() => compareVersions("nope", "1.0.0"));
});

test("up to date, also when this version is newer than the published one", async () => {
  assert.equal(await status(answers(release()), "1.2.0"), "current");
  assert.equal(await status(answers(release()), "1.10.0"), "current");
});

test("an update carries what the page shows", async () => {
  let asked = "";
  const { check, installer } = await checkForUpdate(REPO, "1.1.0", async (url) => {
    asked = url;
    return Response.json(release());
  });
  assert.equal(asked, `https://api.github.com/repos/${REPO}/releases/latest`);
  assert.deepEqual(check, {
    status: "available",
    release: { version: "1.2.0", date: "2027-01-15", notes: "New things", size: 5, installer: true },
  });
  assert.equal(installer?.name, "Dhad-Setup-1.2.0.exe");
});

test("an update without an installer opens the page instead", async () => {
  const { check, installer } = await checkForUpdate(REPO, "1.1.0", answers(release({ assets: [], body: null })));
  assert.equal(installer, null);
  assert.ok(check.status === "available" && !check.release.installer && check.release.notes === "");
});

test("everything that can go wrong has its own answer", async () => {
  assert.equal(await status(() => Promise.reject(new TypeError("fetch failed"))), "offline");
  assert.equal(await status(answers({}, 404)), "no_release");
  assert.equal(await status(answers({}, 403)), "limited");
  assert.equal(await status(answers({}, 429)), "limited");
  assert.equal(await status(answers({}, 500)), "failed");
  assert.equal(await status(answers(release({ tag_name: "newest" }))), "failed");
  assert.equal(await status(async () => new Response("<html>")), "failed");
});

test("only an installer from the same repository is accepted", () => {
  const digest = `sha256:${"a".repeat(64)}`;
  const found = findInstaller([asset("notes.txt"), asset("tool.exe"), asset("Dhad-Setup-1.2.0.exe", { digest })], REPO);
  assert.equal(found?.name, "Dhad-Setup-1.2.0.exe");
  assert.equal(found?.sha256, "a".repeat(64));
  assert.equal(findInstaller([asset("Dhad-Setup-1.2.0.exe.blockmap")], REPO), null);
  assert.equal(findInstaller([asset("x.exe", { browser_download_url: "https://evil.test/x.exe" })], REPO), null);
  assert.equal(findInstaller([asset("..\\..\\x.exe")], REPO), null);
});

test("downloading", async (t) => {
  const folder = await mkdtemp(join(tmpdir(), "dhad-"));
  t.after(() => rm(folder, { recursive: true }));
  const data = Buffer.alloc(200_000, "x");
  const sha256 = createHash("sha256").update(data).digest("hex");
  const installer = { name: "Dhad-Setup-1.2.0.exe", url: "u", size: data.length, sha256 };
  const { signal } = new AbortController();
  const get = (body: Buffer, status = 200) => async () => new Response(new Uint8Array(body), { status });

  await writeFile(join(folder, "Dhad-Setup-1.1.5.exe"), "old");
  const seen: number[] = [];
  const path = await downloadInstaller(installer, folder, get(data), (p) => seen.push(p), signal);
  assert.deepEqual(await readFile(path), data);
  assert.equal(seen.at(-1), 1);
  assert.deepEqual(await readdir(folder), ["Dhad-Setup-1.2.0.exe"]);

  const damaged = Buffer.alloc(data.length, "y");
  await assert.rejects(downloadInstaller(installer, folder, get(damaged), () => {}, signal), /damaged/);
  await assert.rejects(downloadInstaller(installer, folder, get(data.subarray(9)), () => {}, signal), /incomplete/);
  await assert.rejects(downloadInstaller(installer, folder, get(data, 404), () => {}, signal), /404/);
  await assert.rejects(downloadInstaller(installer, folder, get(data), () => {}, AbortSignal.abort()));
  assert.deepEqual(await readdir(folder), [], "nothing half finished is left");
});

test("release notes lose their Markdown marks", () => {
  assert.equal(
    plainText("## New\r\n- **Fast** `mode`\n* إصلاحات\n![](x.png)See [the guide](https://x.y/z)\n<!-- hidden -->"),
    "New\n• Fast mode\n• إصلاحات\nSee the guide",
  );
  assert.equal(
    plainText('<div dir="rtl">\n\n## العربية\n\n- يحفظ `<color>`\n\n</div>\n\n---\n\n## English'),
    "العربية\n\n• يحفظ <color>\n\nEnglish",
  );
});

test("links", () => {
  assert.equal(hasRepo("YOUR_GITHUB_USERNAME/YOUR_REPO_NAME"), false);
  assert.equal(hasRepo("someone"), false);
  assert.equal(hasRepo(REPO), true);
  assert.equal(hasRepo(), true, "this version can find its updates");
  for (const url of Object.values(LINKS)) assert.equal(new URL(url).protocol, "https:");
  assert.ok(LINKS.star.endsWith(GITHUB_REPO));
});
