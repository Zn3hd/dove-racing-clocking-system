# Member and loft GPS coordinates

The racing location belongs to a member's **loft**, not to their phone's current
position or municipality. Migration `011_loft_gps.sql` adds source, reported GPS
accuracy in meters, and capture time to the existing loft latitude/longitude.
Existing locations retain the `manual` source and their verification state.

## Dashboard workflow

The GPS dialog also stores an optional **Address / place name**, shown beside
the member's coordinates in the directory. Enter the matching barangay, town,
province, or street address. GPS capture does not automatically reverse-geocode
or transmit private coordinates to an external address service. The Sison
example supplies its public town-reference label. Address-only text corrections
do not alter coordinates, distance snapshots, or existing GPS verification.
`address` is optional, trimmed, and limited to 500 characters; omitted fields
on older API clients preserve an existing address, while explicit null clears it.

1. Sign in and open **Members**. Select **GPS** next to the member or guest.
2. Enter the loft name and exact decimal latitude/longitude, or select **Use
   this device's location** while physically at that member's loft.
3. The browser requests location permission after the click. The capture fills
   the fields and displays reported accuracy; it does not save automatically.
4. Review and save the location. Reopen **GPS**, independently check the saved
   coordinates at the loft, confirm the checkbox, and verify it.
5. Verified coordinates are used during pigeon/race registration. Existing
   entry snapshots continue to hold their original loft coordinates/distance.

Capture requires a secure origin (the Render HTTPS dashboard or supported local
development browser). It can use GPS/Wi-Fi/network estimates depending on the
device; reported accuracy is not attestation. Denying permission or not having
location support leaves manual entry available. No background tracking is used,
and loft coordinates are never sent to a third-party geocoding service. The race
map (see [race map and loft profiles](race-map.md)) draws release and loft pins in
the browser; it downloads OpenStreetMap background tiles for the area on screen,
so OpenStreetMap learns the general area being viewed, never the coordinates
themselves. Loft records remain visible only through authorized club APIs, and
club members can see the saved location of every loft in their club's races.

Browser GPS on a phone comes from the device's location services, so a VPN does
not change it, but a desktop browser without GPS may estimate position from the
network and report a large accuracy radius. Loft profiles show the capture source
and reported accuracy; anything above ±100 m is labelled "Low GPS accuracy" so the
club can re-check the loft in person before verifying it.
Registering another member does not imply the administrator's phone is at their
loft: use capture only at the actual loft.

## Sison example

The **Sison town example** fills latitude `9.6588`, longitude `125.5286`, from
[PhilAtlas's municipal reference](https://www.philatlas.com/mindanao/caraga/surigao-del-norte/sison.html).
It is explicitly approximate and does not identify a person's exact loft.
Saving it uses `coordinate_source=town_reference`; API and database constraints
prevent verification until an exact manual/device location is recorded. A town
name alone must never assign every member the same racing coordinates.

## API and integrity

`POST /lofts` and `PUT /lofts/{id}` accept `coordinate_source` (`manual`,
`browser_gps`, `town_reference`), `gps_accuracy_m`, and `gps_captured_at`.
Browser GPS requires finite nonnegative accuracy and a timezone-aware capture
time. Other sources do not accept GPS evidence. The source is declared by the
client and is not proof of physical position. `GET /lofts` includes the fields.
Manual clients that omit these optional fields remain compatible.

Changing coordinates or GPS/source evidence clears verification; changes are
blocked while the loft has registered entries in open/active/closed races.
Coordinates must be finite and within legal latitude/longitude bounds. Captured
coordinates are reviewed separately from saving. Club authorization, audits,
one-loft-per-account, and independent verification remain enforced. Locations
are not assigned to existing production accounts automatically.

Browser capture and visual layout need a physical-device acceptance check.
PostgreSQL tests cover source restrictions, saved accuracy/time, authorization,
verification reset, race-distance calculation, and immutable entry snapshots.
