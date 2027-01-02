import assert from "node:assert/strict";
import { existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { test, type TestContext } from "node:test";
import { dataFolder } from "./data-folder.ts";

function appData(t: TestContext, files: Record<string, string>): string {
  const root = mkdtempSync(join(tmpdir(), "dhad-data-"));
  t.after(() => rmSync(root, { recursive: true, force: true }));
  for (const [path, text] of Object.entries(files)) {
    mkdirSync(join(root, path, ".."), { recursive: true });
    writeFileSync(join(root, path), text);
  }
  return root;
}
const read = (...path: string[]) => readFileSync(join(...path), "utf8");

test("a new user gets the new folder", (t) => {
  const root = appData(t, {});
  assert.equal(dataFolder(root), join(root, "Dhad"));
  assert.equal(existsSync(join(root, "Dhad")), false); // Electron makes it
});

test("everything of an older version moves along, once", (t) => {
  const root = appData(t, {
    "taarib/taarib.db": "lines",
    "taarib/taarib.db-wal": "the last lines",
    "taarib/backups/1 Saga/data.pak": "original",
    "taarib/Local Storage/x": "y",
  });
  assert.equal(dataFolder(root), join(root, "Dhad"));
  assert.equal(read(root, "Dhad", "taarib.db"), "lines");
  assert.equal(read(root, "Dhad", "taarib.db-wal"), "the last lines");
  assert.equal(read(root, "Dhad", "backups", "1 Saga", "data.pak"), "original");
  assert.equal(existsSync(join(root, "taarib")), false);
  assert.equal(dataFolder(root), join(root, "Dhad"));
});

test("an empty new folder is no reason to start without the data", (t) => {
  const root = appData(t, { "taarib/taarib.db": "lines" });
  mkdirSync(join(root, "Dhad"));
  assert.equal(dataFolder(root), join(root, "Dhad"));
  assert.equal(read(root, "Dhad", "taarib.db"), "lines");
});

test("data in the new folder is never replaced", (t) => {
  const root = appData(t, { "taarib/taarib.db": "old", "Dhad/taarib.db": "new" });
  assert.equal(dataFolder(root), join(root, "Dhad"));
  assert.equal(read(root, "Dhad", "taarib.db"), "new");
  assert.equal(read(root, "taarib", "taarib.db"), "old");
});

test("when the move is impossible, the old folder is used as it is", (t) => {
  const root = appData(t, { "taarib/taarib.db": "lines", "Dhad/notes.txt": "someone else's" });
  assert.equal(dataFolder(root, 0), join(root, "taarib"));
  assert.equal(read(root, "taarib", "taarib.db"), "lines");
  assert.equal(read(root, "Dhad", "notes.txt"), "someone else's");
});
