# 0004 Vanilla JS dashboards under a strict CSP

**Context.** Admin, member and guest pages handle sign-in tokens and show data from other users.

**Options.** (a) A framework with a build step; (b) plain JavaScript modules served as static
files under `script-src 'self'`.

**Decision.** (b). Shared modules (`race-map.js`, `feed-messages.js`, `quick-scan.js`, …) take a
host-provided `call` adapter. Data is rendered with `textContent`; tokens stay in memory.

**Consequences.** Small attack surface and no build tooling. More manual DOM code. Revisit if
the pages grow past what one person can keep consistent (for example `app.js` beyond ~1,000 lines).
