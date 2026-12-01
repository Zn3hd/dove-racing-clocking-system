# Race schedule, start and automatic end

Every race has a **release time** and a **race end** set before registration
opens. The schedule is public to the club, so no one can quietly start early,
cut a race short or keep it open for a late bird.

## Setting it up

1. **Race operations → Create a race**: enter the release date and time, the race
   end date and time and, optionally, a **race director**.
2. Registration can only open once both times are set and the release is still in
   the future. From then on the times are locked: changes need a reason.

## Who can start the race

- The **chairman** (as administrator of the race's club), or
- The race's **race director**, chosen per race **by the chairman** from the
  club's members and officials (not guests). A director who is a member starts the race from the
  member **Race day** page, under **Races you direct**.

The **Start race** button works only within **30 minutes before or after** the
scheduled release. It asks for confirmation and records the release on the
server's clock. If the release is delayed beyond that window, reschedule first.

## How the race ends

Clocking closes **automatically at the race end**; nobody has to press anything.
Arrivals received at or after the end are refused, even before the race is shown as
closed, and the closing is logged.

**Close early** is only possible once every registered pigeon has an arrival that
was not rejected. Otherwise the race waits for its scheduled end.

## Rescheduling

| Race state | What can change | Reason |
|---|---|---|
| Draft | Release and end | Optional |
| Registration open | Release and end (release must stay in the future) | Required |
| Started | End only, and only **later** (extend) | Required |
| Closed | Nothing | — |

Only the chairman or the race director can reschedule once registration is open.
Every change is kept in the **schedule history** with who made it, when and why.
The latest change is shown as a notice on the admin Live race and member Race day
pages.

## Countdowns

The admin Live race page, the member Race day page and the race director panel
show a live countdown:

- **Release in 2 d 04:15:10** before the start
- **Release due … ago** when the release time has passed but nobody started yet
- **Clocking closes in 06:42:03** during the race
- **Clocking closed** afterwards

Countdowns use the server's time, so a wrong phone clock does not change them.

## API

- `POST /races` accepts `scheduled_release_at`, `scheduled_end_at` and `race_director_id`.
- `GET /races/{id}/schedule`: schedule, director, start window, history, and
  `can_start` / `can_reschedule` for the signed-in user.
- `PUT /races/{id}/schedule`: `{scheduled_release_at, scheduled_end_at, reason}`.
- `PUT /races/{id}/director`: `{user_id}` or `{user_id: null}`, before the start.
- `GET /races/directing`: races the signed-in user directs.
- `POST /races/{id}/activate`: start the race (chairman or race director, in the window).
- Live, member standings and race map responses include a `schedule` object.

Times must include a time zone. Migration: `018_race_schedule.sql`.
