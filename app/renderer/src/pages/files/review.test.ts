import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { isHeavy } from "../../models.ts";
import { allChosen, failedFirst, pathParts, suggestedFonts, toggleAll, toggleFont, toTop } from "./review.ts";
import type { FontFile } from "./types.ts";

test("files with failed strings come first and the rest keep their order", () => {
  const files = [["a", 0], ["b", 2], ["c", 0], ["d", 1]].map(([path, errors]) => ({ path, errors: errors as number }));
  assert.equal(failedFirst(files).map((f) => f.path).join(""), "bdac");
  assert.equal(files[0].path, "a", "the original list is not changed");
});

test("one button selects a whole section, then none of it, and leaves the other section alone", () => {
  const section = [{ path: "a" }, { path: "b" }];
  const some = new Set(["a", "other"]);
  assert.equal(allChosen(some, section), false);
  const all = toggleAll(some, section);
  assert.deepEqual([...all].sort(), ["a", "b", "other"]);
  assert.equal(allChosen(all, section), true);
  assert.deepEqual([...toggleAll(all, section)], ["other"]);
  assert.deepEqual([...some], ["a", "other"]);
});

test("another page of strings starts at its top, at once", () => {
  const asked: unknown[] = [];
  const main = { scrollTo: (to: unknown) => asked.push(to) } as unknown as Element;
  toTop({ closest: (name: string) => (name === "main" ? main : null) } as Pick<Element, "closest">);
  toTop(null);
  assert.deepEqual(asked, [{ top: 0, behavior: "instant" }]);
});

test("a long path wraps only after a slash", () => {
  const path = "Subnautica_Data/StreamingAssets/SNUnmanagedData/LanguageFiles/(GAME PREVIEW) English.json";
  const { parts, archive } = pathParts(path);
  assert.equal(parts.join("").replaceAll("\u00a0", " "), path);
  assert.ok(parts.slice(0, -1).every((part) => part.endsWith("/")));
  assert.equal(parts.at(-1), "(GAME\u00a0PREVIEW)\u00a0English.json");
  assert.equal(archive, null);
});

test("a file inside an Unreal archive shows its own path and the archive's name", () => {
  const { parts, archive } = pathParts("Game/Content/Paks/pakchunk0-Windows.pak|Game/Content/Localization/en/Game.locres");
  assert.equal(parts.join(""), "Game/Content/Localization/en/Game.locres");
  assert.equal(archive, "pakchunk0-Windows.pak");
});

test("only models of 7B and more are called heavy", () => {
  for (const name of ["qwen2.5:7b", "aya-expanse:8b", "qwen2.5:14b", "llama3.1:70b-instruct-q4_K_M", "mixtral:8x7b", "zephyr:7B"]) {
    assert.ok(isHeavy(name), name);
  }
  for (const name of ["qwen2.5:3b", "gemma2:2b", "gemma3:4b", "llama3.2:1b", "qwen2.5:0.5b", "phi3:3.8b", "my-model", ""]) {
    assert.ok(!isHeavy(name), name);
  }
});

test("every notice about a game's files is explained in both languages", () => {
  const source = readFileSync(new URL("../../strings.ts", import.meta.url), "utf8");
  const notices = ["encrypted", "key", "compressed", "packed", "signed"].flatMap((c) => [`scan_${c}`, `scan_${c}_hint`]);
  const errors = ["locked", "key", "compression", "damaged", "changed"].map((c) => `error_pak_${c}`);
  for (const key of [...notices, ...errors, "error_gibberish", "live_heavy", "fonts_packed_hint", "legacy_not_boxes", "patched_pak"]) {
    const found = [...source.matchAll(new RegExp(`^  ${key}: "(.+)",$`, "gm"))].map((m) => m[1]);
    assert.equal(found.length, 2, key);
    assert.match(found[1], /[\u0600-\u06ff]/, key);
  }
  assert.match(source, /scan_packed_hint: ".*Live Translation \(Full Screen or Region\)/);
});

const font = (path: string, more: Partial<FontFile> = {}): FontFile => ({
  path, name: path, kind: "font", linked: [], suggested: true, family: "", arabic: false, shapes: false,
  state: "none", error: null, ...more,
});

test("fonts that lack Arabic are suggested, and those for other scripts only if there is nothing else", () => {
  const other = font("cjk", { suggested: false });
  assert.deepEqual([...suggestedFonts([font("a"), other, font("b", { arabic: true, suggested: false })])], ["a"]);
  assert.deepEqual([...suggestedFonts([other])], ["cjk"]);
  const done = font("a", { arabic: true, suggested: false, state: "applied" });
  assert.deepEqual([...suggestedFonts([done, other])], [], "nothing more after the replacement");
  assert.deepEqual([...suggestedFonts([font("x", { suggested: false, error: { code: "font_bitmap", message: "" } })])], []);
});

test("fonts that belong together are chosen and left out together", () => {
  const fonts = [font("ttf", { linked: ["a", "b"] }), font("a", { linked: ["ttf"] }), font("b", { linked: ["ttf"] }), font("c")];
  const chosen = toggleFont(new Set(["c"]), fonts, "a");
  assert.deepEqual([...chosen].sort(), ["a", "b", "c", "ttf"]);
  assert.deepEqual([...toggleFont(chosen, fonts, "ttf")], ["c"]);
});
