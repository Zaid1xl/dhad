import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { isCurrent, outcomeOf, reasonOf, startLabel } from "./outcome.ts";

// strings.ts needs React, so its texts are read from the file: English first, then Arabic.
const source = readFileSync(new URL("../../strings.ts", import.meta.url), "utf8");
function text(key: string, values: Record<string, number | string>): string[] {
  const found = [...source.matchAll(new RegExp(`^  ${key}: "(.*)",$`, "gm"))].map((m) => m[1]);
  assert.equal(found.length, 2, `${key} in both languages`);
  return found.map((s) => s.replace(/\{(\w+)\}/g, (_, name: string) => String(values[name])));
}
const banner = (job: Parameters<typeof outcomeOf>[0]) => {
  const { text: key, failed } = outcomeOf(job);
  const main = text(key, job);
  return failed ? main.map((s, i) => `${s} · ${text("files_job_errors", { count: failed })[i]}`) : main;
};

test("a batch with failures is never shown as complete", () => {
  const job = { status: "finished" as const, total: 34, done: 25, errors: 9 };
  assert.equal(outcomeOf(job).tone, "warning");
  assert.deepEqual(banner(job), ["Translation finished: 25 of 34 · 9 failed", "تُرجم 25 من 34 · تعذّر 9"]);
});

test("a batch without failures is", () => {
  const job = { status: "finished" as const, total: 34, done: 34, errors: 0 };
  assert.equal(outcomeOf(job).tone, "good");
  assert.deepEqual(banner(job), ["Finished: 34 of 34.", "اكتملت الترجمة: 34 من 34."]);
});

test("a stopped batch is not good news either", () => {
  for (const status of ["stopped", "failed"] as const) {
    assert.equal(outcomeOf({ status, total: 34, done: 10, errors: 0 }).tone, "warning");
  }
});

test("the button says when it retries failed strings", () => {
  assert.equal(startLabel(34, 0), "files_translate");
  assert.equal(startLabel(20, 9), "files_translate_rest");
  const label = text(startLabel(9, 9), { count: 9 });
  assert.deepEqual(label, ["Retry failed strings (9)", "إعادة محاولة النصوص المتعذّرة (9)"]);
});

test("the banner goes once a failed string was fixed by hand", () => {
  const job = { status: "finished" as const, total: 34, done: 25, errors: 9 };
  assert.equal(isCurrent(job, 9), true);
  assert.equal(isCurrent(job, 8), false);
});

test("the reason for a failure names the tags, line breaks included", () => {
  const words = { missing: "ناقص:", unexpected: "زائد:" };
  const reason = (message: string, code = "tags") => reasonOf({ code, message }, words).message;
  assert.equal(reason("missing <b>, </b>; unexpected {1}"), "ناقص: \u2066<b>, </b>\u2069; زائد: \u2066{1}\u2069");
  assert.equal(reason("missing \n"), "ناقص: \u2066↵\u2069");
  assert.equal(reason("missing x", "provider"), "missing x");
});
