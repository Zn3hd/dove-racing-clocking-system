# Race map, podium and loft profiles

The admin **Live race** page and the member **Race day** page show a
**Podium and race map** panel for the selected race.

## What it shows

- **Winner / Leading now**: the fastest ranked pigeon on the member (or combined)
  leaderboard. It reads "Winner" once the race is closed. Results stay provisional;
  official finalization is still disabled.
- **Podium**: 1st, 2nd and 3rd (gold, silver, bronze). With separate guest ranking,
  a guest podium is shown below. Ties share a rank, as on the leaderboard.
- **Map**: the release point (R) and every loft in the race, at the coordinates
  snapshotted when each pigeon was registered. Lines join the release point to
  each loft; top-3 lofts are numbered and coloured, arrived lofts are green and
  lofts with no arrival yet are white. **All lofts** lists the same information as
  text, sorted by distance.
- **Loft profile** (select a loft on the podium, map or list): photo, owner,
  address, coordinates, how the location was captured (phone GPS with reported
  accuracy, entered by hand, or town reference), club verification, the loft's
  pigeons in the selected race with time, speed and rank, and race history with
  wins, top-3 finishes and best rank.

The live standings also highlight ranks 1–3 on both pages.

## Who can see what

| | Club admin | Club member | Guest |
|---|---|---|---|
| Race map and podium | Yes | Yes, for their club's races | No |
| Loft profiles | Club lofts | Lofts of members/guests in their club | No |
| Change a loft photo | Any club loft | Own loft only | No |

Members never see simulated (test) arrivals; admins see them labelled "Test".

## Loft photos

JPEG, PNG or WebP up to 10 MB. The server re-encodes every upload to a JPEG of at
most 1280 px, which removes embedded metadata such as the photo's GPS position,
and stores it in PostgreSQL (`loft_photos`, migration `017_loft_photos.sql`), so
photos survive redeploys on hosts with temporary disks.

## Map background

Map tiles come from `https://tile.openstreetmap.org`, which the dashboard's Content
Security Policy allows for images only. OpenStreetMap receives tile requests for
the area on screen (not the loft coordinates) and requires a Referer, which the map
sends just for tile requests. Follow the
[OpenStreetMap tile usage policy](https://operations.osmfoundation.org/policies/tiles/);
for heavy use, switch to a commercial tile provider. If tiles cannot load, the
pins and lines are still drawn to scale on a plain background.

## API

- `GET /races/{race_id}/map` — release point, lofts, podium and leader.
- `GET /lofts/{loft_id}/profile?race_id=` — loft details, race pigeons, history.
- `GET|PUT|DELETE /lofts/{loft_id}/photo` — photo bytes; `PUT` takes the raw image
  body with its `Content-Type`.
