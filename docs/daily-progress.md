
## 2026-10-31 (Asia/Manila)

- 5d371fb Implement ESP32 UART firmware, direct HID capture and guest QR scanning
- 2539ece Add configurable reader profiles and TCP gateway adapter
- 5c422c1 Add loft address labels alongside member GPS coordinates
- 5b5ca6d Add member loft GPS capture and independently verified location workflow
- 26d6db4 Fix validation boundary fixture JSON construction
- b853ec8 Validate suspicious arrivals and enforce simulator result guards
- f22f4c6 Add live provisional race standings and explicit capture provenance
- 6a5df32 Add hardware-independent RFID gateway with durable offline evidence
- d5cc7ee Rename dashboard branding to Pigeon Racing Clocking System
- a01fc1b Add same-origin club administration dashboard and member workflows
- 1245aac Exclude physically rejected arrivals and test complete guest race workflow
- 6a024fc Scope club assets and race administration with guarded management workflows
- 245f575 Harden club membership creation and cover club administration
- 42e7a4e Register club management routes
- d215e04 Enable safe migration 008 for clubs
- f33b289 Implement guarded single-club creation and membership endpoints
- a4cefba Add club and membership schema without changing existing race records
- b6d75c9 Add authenticated password change with current-password verification
- 243aac1 Register one-time admin bootstrap route
- d56a356 Add guarded first-admin bootstrap endpoint
- a9a8cdf docs(deploy): document safe Render migration rollout and recovery
- 5f84915 feat(deploy): add locked, checksum-verified PostgreSQL migration runner

## 2026-11-01 (Asia/Manila)

- 5bd132b Add reader setup and live gateway monitoring
- 703b614 Complete QR clocking reliability and race administration workflows
- 5d371fb Implement ESP32 UART firmware, direct HID capture and guest QR scanning
- 2539ece Add configurable reader profiles and TCP gateway adapter
- 5c422c1 Add loft address labels alongside member GPS coordinates
- 5b5ca6d Add member loft GPS capture and independently verified location workflow
- 26d6db4 Fix validation boundary fixture JSON construction
- b853ec8 Validate suspicious arrivals and enforce simulator result guards
- f22f4c6 Add live provisional race standings and explicit capture provenance
- 6a5df32 Add hardware-independent RFID gateway with durable offline evidence
- d5cc7ee Rename dashboard branding to Pigeon Racing Clocking System
- a01fc1b Add same-origin club administration dashboard and member workflows
- 1245aac Exclude physically rejected arrivals and test complete guest race workflow
- 6a024fc Scope club assets and race administration with guarded management workflows

## 2026-11-04 (Asia/Manila)

- 1f27377 Cover pigeon edits, validation, duplicates, isolation and reset
- 6e01a41 Open pigeon edit screen from demo club list
- bbd94be Add pigeon edit form and confirmation for browser sandbox
- 842500f Add pigeon preview update API helper
- fb6bcf9 Add validated preview-only pigeon update with duplicate ring checks
- 8d13d28 Flutter Web: edit demo participants with confirmation and validation (#6)
- f8d6d4c Flutter Web: interactive isolated club-management sandbox (#5)
- 22c6e71 Flutter Web: safe read-only PR previews with optional Cloudflare Pages deployment (#4)
- 417a3c8 Test authenticated management requests and club scoping
- 8f3b693 Add club management navigation and refresh after registration
- a2ccdee Prefill race validation speed defaults
- 298671b Implement authenticated participant, pigeon and draft race forms
- 7b0a147 Add authenticated club management create APIs and loft listing
- 3cf60df Test chairman permissions and scoped dashboard API requests
- 35e42ad Support chairman and president dashboards with read-only club records
- 99dccc3 Expose authorized participant, pigeon and race listing API calls
- a0d0315 Remove generated MyApp template test before Flutter analysis
- 4d7748d Fix Dart interpolation analyzer lint
- 4d3c715 Remove unused Flutter test import
- d0603b9 Flutter Phase 1: add API/session tests and Android build CI
- 8f4b117 Flutter Phase 1: add API/session tests and Android build CI
- 35d84f5 Flutter Phase 1: add API/session tests and Android build CI
- 7da0b29 Fix session cleanup after failed account verification and unauthorized dashboard
- d0d45fc Allow configurable HTTPS API URL for Flutter builds
- 2c85688 Flutter Phase 1: implement sign-in and club dashboard
- f77a9ad Flutter Phase 1: add mobile/README.md
- bcd8e07 Flutter Phase 1: add mobile/lib/session.dart
- 2b73bf1 Flutter Phase 1: add mobile/lib/api.dart
- f7918bc Flutter Phase 1: add mobile/pubspec.yaml

## 2026-11-15 (Asia/Manila)

- dc85b8f Improve clocking reliability, dashboard workflows and operator documentation

## 2026-11-17 (Asia/Manila)

- e6f7b36 Update QR browser test for reader invitation revocation control
- d4ac970 Pin Flutter CI to the locally validated SDK version
- 58bb32e Add secure owner reader enrollment and durable mobile clocking pilot

## 2026-11-18 (Asia/Manila)

- a37d534 Verify notification separation in Flight Deck layout
- bae89f0 Build Flight Deck live race command center
- f6ad4f6 Polish responsive web frontend and QR arrival workflow

## 2026-11-29 (Asia/Manila)

- 3c9cc74 Refresh the web interface with the Refined Flight Deck design
- a359fbb Test dashboard session renewal and member exclusion of simulated scans
- b96d6e2 Fix scan findings: proxy-aware rate limits and secure storage v10
- 786a8b4 Add weekly maintenance skills and withdraw spoofable proxy advice
- 80abb30 Ignore PlatformIO compile database and record firmware build

## 2026-12-01 (Asia/Manila)

- 4c973d4 fix: only the chairman chooses the race director
- 8f5ccb5 feat: race schedule, start roles, automatic end and countdowns
- 333c355 ci: let the mock race create the test club when none exists
- 16cba83 ci: run the mock race against the test deployment
- b76582c test: add end-to-end mock race script
- 9c524a0 fix: keep race map from widening the page; cover it in browser tests
- 10e22e3 feat: race map, podium and loft profiles
- 4b2a3a0 fix: keep server receipt time for queued clocking arrivals
- be131f2 Accept hosted PostgreSQL URLs as Neon and Render provide them

## 2026-12-02 (Asia/Manila)

- 4c1fd18 One type scale, 44 px tap targets, contrast fixes
- bff3ffb Member page: one race card and a reading column
- 7c22bd4 Restore the parametrize decorator lost in the merge
- e324b1c Member self-registration with chairman approval
- f8518be Admin live header: time remaining first, no wrapping on phones
- 0640c76 Plan multi-club, member self-registration and the site admin role
- 699839a One sign-in screen for officials, members and QR clocking
- 5bb6d6a Changelog: blank line between sections
- 13724ee Design audit fixes: sign-out on sign-in screen, PHT times, race clock
- 80aee3c Add PLAN.md: delivery plan from testing to the first season
- a584a12 M0: one race access rule, conventions and operations guide
- fb61bb6 Let club members follow published races without an entry

## 2026-12-04 (Asia/Manila)

- b61773b Record the pricing and licensing decision (ADR 0009)
- 16e5fa5 Free hosting while testing; paid always-on hosting at go-live

## 2026-12-05 (Asia/Manila)

- 3b949b9 Plan scaling and hosting growth (ADR 0010)
- 6ee78de Polish batch 2: grouped Race operations, in-page confirmations
