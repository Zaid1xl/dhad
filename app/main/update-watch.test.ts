import assert from "node:assert/strict";
import { mock, test } from "node:test";
import type { UpdateCheck, UpdateNotice } from "../shared.ts";
import { FIRST_CHECK_MS, NEXT_CHECK_MS, UpdateWatch } from "./update-watch.ts";

const available = (version: string): UpdateCheck => ({
  status: "available",
  release: { version, date: "2027-02-01", notes: "", size: 5, installer: true },
});

function setUp(answer: () => Promise<UpdateCheck>, enabled = () => true) {
  const told: UpdateNotice[] = [];
  let checks = 0;
  const watch = new UpdateWatch(
    () => {
      checks++;
      return answer();
    },
    async () => enabled(),
    (notice) => told.push(notice),
  );
  return { watch, told, checks: () => checks };
}
const settle = async () => {
  for (let i = 0; i < 10; i++) await Promise.resolve();
};

test("checks shortly after the start, then every six hours", async (t) => {
  t.mock.timers.enable({ apis: ["setTimeout"] });
  const { watch, checks } = setUp(async () => ({ status: "current" }));
  watch.start();
  assert.ok(FIRST_CHECK_MS >= 4000 && FIRST_CHECK_MS <= 5000);
  t.mock.timers.tick(FIRST_CHECK_MS - 1);
  await settle();
  assert.equal(checks(), 0);
  t.mock.timers.tick(1);
  await settle();
  assert.equal(checks(), 1);
  assert.equal(NEXT_CHECK_MS, 6 * 3600 * 1000);
  t.mock.timers.tick(NEXT_CHECK_MS);
  await settle();
  assert.equal(checks(), 2);
  watch.stop();
  t.mock.timers.tick(NEXT_CHECK_MS);
  await settle();
  assert.equal(checks(), 2);
});

test("a newer version is announced once", async () => {
  const { watch, told } = setUp(async () => available("1.3.0"));
  await watch.look();
  await watch.look();
  assert.equal(told.length, 1);
  assert.equal(told[0].release.version, "1.3.0");
  assert.equal(told[0].dismissed, false);
});

test("every kind of failure stays silent, and the next check still comes", async (t) => {
  const error = mock.method(console, "error");
  for (const status of ["offline", "limited", "failed", "no_release", "not_set_up", "current"] as const) {
    const { watch, told } = setUp(async () => ({ status }));
    await watch.look();
    assert.deepEqual(told, [], status);
  }
  t.mock.timers.enable({ apis: ["setTimeout"] });
  const { watch, told, checks } = setUp(() => Promise.reject(new Error("no network")));
  watch.start();
  t.mock.timers.tick(FIRST_CHECK_MS);
  await settle();
  t.mock.timers.tick(NEXT_CHECK_MS);
  await settle();
  watch.stop();
  assert.equal(checks(), 2);
  assert.deepEqual(told, []);
  assert.equal(error.mock.callCount(), 0);
});

test("the setting is respected, also when it changes later", async () => {
  let on = false;
  const { watch, told, checks } = setUp(async () => available("1.3.0"), () => on);
  await watch.look();
  assert.equal(checks(), 0);
  on = true;
  await watch.look();
  assert.equal(told.length, 1);
});

test("Later hides the banner for the whole session, but the update stays known", async () => {
  let version = "1.3.0";
  const { watch, told } = setUp(async () => available(version));
  await watch.look();
  watch.later();
  assert.equal(watch.current()?.dismissed, true);
  await watch.look();
  assert.equal(told.length, 2);
  version = "1.4.0";
  await watch.look();
  assert.equal(watch.current()?.release.version, "1.4.0");
  assert.equal(watch.current()?.dismissed, true);
});
