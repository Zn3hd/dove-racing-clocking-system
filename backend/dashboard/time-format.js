/* One way to show times everywhere: Philippine time, 24-hour clock, labelled PHT.
   The server's receipt time is the arrival time, so every page must show it the same way. */
(function (root) {
  "use strict";
  const TZ = "Asia/Manila";
  const fmt = (options) => new Intl.DateTimeFormat("en-PH", { timeZone: TZ, hour12: false, ...options });
  const DATE_TIME = fmt({ month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" });
  const DATE_TIME_SECONDS = fmt({ month: "short", day: "numeric", hour: "2-digit", minute: "2-digit", second: "2-digit" });
  const CLOCK = fmt({ hour: "2-digit", minute: "2-digit", second: "2-digit" });
  const valid = (value) => value != null && value !== "" && !Number.isNaN(new Date(value).getTime());
  const PHTime = {
    /* "Nov 17, 18:00 PHT" */
    dateTime: (value, fallback = "—") => valid(value) ? DATE_TIME.format(new Date(value)) + " PHT" : fallback,
    /* "Nov 17, 18:00:42 PHT", for arrival evidence */
    dateTimeSeconds: (value, fallback = "—") => valid(value) ? DATE_TIME_SECONDS.format(new Date(value)) + " PHT" : fallback,
    /* "18:00:42 PHT" */
    clock: (value = Date.now(), fallback = "—") => valid(value) ? CLOCK.format(new Date(value)) + " PHT" : fallback,
  };
  if (typeof module !== "undefined" && module.exports) module.exports = PHTime;
  else root.PHTime = PHTime;
})(this);
