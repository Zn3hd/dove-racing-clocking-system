const test = require("node:test");
const assert = require("node:assert/strict");
const PHTime = require("../dashboard/time-format.js");

test("times are shown in Philippine time with a PHT label, whatever the device zone", () => {
  // 10:00 UTC is 18:00 in Manila.
  assert.equal(PHTime.dateTime("2026-11-17T10:00:00Z"), "Nov 17, 18:00 PHT");
  assert.equal(PHTime.dateTimeSeconds("2026-11-17T10:00:42Z"), "Nov 17, 18:00:42 PHT");
  assert.equal(PHTime.clock("2026-11-16T23:59:05Z"), "07:59:05 PHT");
});

test("missing or invalid times fall back instead of showing 'Invalid Date'", () => {
  assert.equal(PHTime.dateTime(null), "—");
  assert.equal(PHTime.dateTimeSeconds(undefined, "never"), "never");
  assert.equal(PHTime.clock("not a date"), "—");
});
