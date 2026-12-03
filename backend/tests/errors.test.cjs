const test = require("node:test");
const assert = require("node:assert/strict");
const HumanError = require("../dashboard/errors.js");

test("status codes become plain sentences, never raw codes", () => {
  assert.equal(HumanError.forStatus(404), "That item could not be found. It may have been removed.");
  assert.equal(HumanError.forStatus(429), "Too many attempts. Please wait a minute and try again.");
  assert.match(HumanError.forStatus(503), /server had a problem/);
  assert.match(HumanError.forStatus(422), /missing or not valid/);
  for (const status of [400, 401, 403, 404, 409, 413, 418, 429, 500, 502]) {
    assert.doesNotMatch(HumanError.forStatus(status), /\d{3}/);
  }
  assert.match(HumanError.offline, /internet connection/);
});
