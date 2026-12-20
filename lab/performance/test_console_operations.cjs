const assert = require("node:assert/strict");
const { test } = require("node:test");
const { periodicSampleTargets } = require("./check-console-operations.cjs");

test("short and absent workloads keep the five initial samples", () => {
  assert.deepEqual(periodicSampleTargets(), []);
  assert.deepEqual(periodicSampleTargets(300), []);
});

test("thirty minutes schedules 29 additional samples ending one minute before drain", () => {
  const targets = periodicSampleTargets(1800);
  assert.equal(targets.length, 29);
  assert.equal(targets[0], 60_000);
  assert.equal(targets.at(-1), 1_740_000);
  assert.ok(targets.slice(1).every((target, index) => target - targets[index] === 60_000));
  assert.equal(periodicSampleTargets(301).at(-1), 241_000);
});

test("invalid workload durations are rejected", () => {
  for (const invalid of [null, 0, 9, 1801, "1800", 1800.5]) {
    assert.throws(() => periodicSampleTargets(invalid));
  }
});
