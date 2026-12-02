# Frontend improvement plan

From the design audit of 2 December 2026 (admin, member, QR scan, sign-in screens and Help at
390 px and 1366 px). Target: done before the **M1 dry run**, when officials and members first use
the app for real (see `PLAN.md`). Each step is one pull request with screenshots at phone and
desktop width and passing browser tests.

## Done (fixes)
- [x] **Sign out showed on the member sign-in screen.** A stylesheet's `display` beat the `hidden`
  attribute. `theme.css` now makes `[hidden]` always hide; regression test added.
- [x] **One time format, always Philippine time.** `time-format.js` (`PHTime.dateTime`,
  `dateTimeSeconds`, `clock`) replaces the places that used the phone's own time zone and locale
  ("11/16/2026, 10:00:00 PM", "Updated 4:20:40 AM"). Unit tests run in another time zone.
- [x] **Admin race clock.** After 24 hours it shows days and hours ("15 d 6 h") instead of
  "366:20:42".
- [x] **Duplicate leader banner removed while racing.** The podium shows first place; the banner
  now appears only for the **winner** once the race has finished.

## Step 1: one sign-in screen (≈1 day) — done
Today there are three designs: admin (navy hero, "A clear view of your club"), member (app header
plus card titled "Race day") and QR (plain card, tiny 11 px brand link).
- One shared layout: brand header, a single card, a role chip (Administrator / Member /
  QR clocking), the same field styles and the same footer links.
- Role switcher as three equal chips in one row (no wrapping at 320 px).
- QR page keeps "Scan first" above the sign-in form.
- **Done when** the three screens look like one product at 320, 390 and 1366 px, and the existing
  sign-in browser tests pass unchanged.
- [x] Done: `signin.css` plus shared markup on all three pages; `test_one_signin_design_for_every_role`
  checks brand, title, one-row chips and no sideways scroll at 320, 390 and 1366 px. The old admin
  hero styles (`.login-layout`, `.login-story`) are now unused; remove them in step 4.

## Step 2: calmer admin live header (≈0.5 day) — done
- Race status and **time remaining** are the headline; the elapsed clock becomes secondary.
- Phone: shorter navigation labels ("Members", "Races", "Live") so nothing wraps; the race selector
  gets its own full-width line above "Reload races".
- **Done when** nothing wraps or truncates in the admin header at 320–390 px.
- [x] Done: the countdown is the big clock; elapsed time is one small line under it; phones show
  race → time remaining → schedule change → controls; nav shows "Members / Races / Live" on
  phones (full names kept for screen readers); `test_admin_live_header_leads_with_time_remaining`.
  A very long race name can still be cut off inside the native dropdown at 320 px.

## Step 3: tidier member page (≈1 day) — done
- Race picker moves **inside** the race summary card; "Welcome / Updated / Refresh" becomes one
  small line in that card (the extra toolbar row goes).
- Desktop: the feed and rankings sit in a centred column (~680 px) instead of 1,340 px lines.
- The camera button never covers content (bottom padding equal to the button stack).
- "Live, not official" becomes a quiet badge instead of a link-like highlight.
- **Done when** the first screen on a phone shows tabs, race, status and the first post.
- [x] Done: one race card (badge, race switcher, Refresh, status, "Welcome · Updated" line); the
  toolbar row and the separate picker card are gone; a 720 px reading column on desktop; bottom
  space so the camera button never covers the last post;
  `test_member_page_has_one_race_card_and_a_clear_reading_column`.

## Step 4: type scale, tap targets and contrast (≈1 day) — done
- Six font sizes only: **12, 14, 16, 20, 28, 40 px** (today the admin page uses 18). Nothing
  below 12 px; 13 px minimum for anything people need to read (podium loft names, feed role
  badges and dates are 10–11.7 px today).
- Tap targets at least 44 px (or a 44 px hit area) for: "Show password" checkbox, feed "Hide",
  map + / −, podium loft links, Help / What's new links, Help page navigation.
- Contrast: silver podium number (2.95 : 1 → ≥ 3 : 1) and the "qualifying pigeon(s)" note
  (4.16 : 1 → ≥ 4.5 : 1).
- **Done when** an automated audit (the script used for this review) reports no text under 12 px,
  no targets under 40 px on the main flows and no contrast failures.
- [x] Done (`polish.css`, loaded last on every page):
  - Type scale is **12 · 13 · 14 · 16 · 20 · 28 · 40 px** (13 px added for readable small text);
    the admin page went from 17 sizes to 7, and nothing is under 12 px.
    `test_text_stays_on_the_type_scale` checks seven screens at phone and desktop width.
  - Tap targets of 44 px for podium loft links, map + / −, "show more" toggles, feed Hide, Help
    and What's new links, Sign out, leaderboard tabs and Help navigation. Exempt by the WCAG rule:
    links inside sentences, the map's attribution link and visually hidden inputs whose label is
    the target.
  - Contrast: map pin numbers now sit on darker medal colours; the grey insight note is darker.
    (The audit's earlier "Live race" warning was a measurement error on a translucent background.)
  - Unused admin sign-in hero styles removed from `styles.css`, `interface.css` and `theme.css`.

## Later (backlog)
- A short style guide page (colours, type scale, buttons, cards) so new screens stay consistent.
- Dark mode for night clocking at the loft.
