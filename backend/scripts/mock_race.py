"""End-to-end mock race against a running API (local or a test deployment).

Runs a complete race through the public API and checks the results:

  setup     club members, guests, lofts, pigeons, RFID rings, simulator readers
  race      create, open, register entries, issue guest QR tokens, release
  arrivals  a burst of simultaneous reader arrivals, guest QR and mobile claims,
            an offline-buffered reader arrival, message replay, a too-fast
            pigeon and a below-minimum pigeon
  security  wrong device token, cross-account and wrong-role requests
  review    approve clean events, reject flagged ones
  results   leaderboard speeds re-calculated independently, ranks, flags
  schedule  reschedule rules, early close refused, end extended, automatic close
            at the scheduled end; official finalization is expected to stay disabled

Uses only the Python standard library. Every record it creates is prefixed
"Mock <run id>" and stays in the database (the API has no delete endpoints),
so point it at a test deployment, never at real club data. Reader tokens it
provisions are revoked at the end.

Usage:
  MOCK_ADMIN_EMAIL=... MOCK_ADMIN_PASSWORD=... \\
      python scripts/mock_race.py https://your-test-api.onrender.com

The admin account must be a club administrator. If the database has no club
yet, pass --create-club (this is a single-club system: the club it creates is
the one and only club).
"""
from __future__ import annotations

import argparse
import getpass
import json
import math
import os
import secrets
import statistics
import sys
import time
import urllib.error
import urllib.request
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

EARTH_RADIUS_M = 6371008.8  # Same mean radius the backend uses.
METERS_PER_DEG_LAT = EARTH_RADIUS_M * math.pi / 180
PROTOCOL = "mock-race-v1"
PASSWORD = "mock-race-" + secrets.token_urlsafe(12)  # Shared by this run's test accounts.


# ---------------------------------------------------------------- reporting

class Report:
    def __init__(self) -> None:
        self.rows: list[tuple[str, str, str]] = []

    def check(self, name: str, ok: bool, detail: str = "") -> bool:
        self.rows.append(("PASS" if ok else "FAIL", name, detail))
        print(f"  [{'PASS' if ok else 'FAIL'}] {name}" + (f" - {detail}" if detail else ""), flush=True)
        return ok

    def info(self, name: str, detail: str) -> None:
        self.rows.append(("INFO", name, detail))
        print(f"  [INFO] {name} - {detail}", flush=True)

    @property
    def failures(self) -> int:
        return sum(1 for status, _, _ in self.rows if status == "FAIL")


def section(title: str) -> None:
    print(f"\n== {title}", flush=True)


class Abort(Exception):
    """A setup step failed; later steps cannot run."""


# ---------------------------------------------------------------- HTTP

class Api:
    def __init__(self, base_url: str, timeout: float) -> None:
        self.base = base_url.rstrip("/")
        self.timeout = timeout

    def call(self, method: str, path: str, body=None, token: str | None = None,
             headers: dict | None = None) -> tuple[int, object, float]:
        data = None if body is None else json.dumps(body, default=str).encode()
        request = urllib.request.Request(self.base + path, data=data, method=method)
        request.add_header("Accept", "application/json")
        if data is not None:
            request.add_header("Content-Type", "application/json")
        if token:
            request.add_header("Authorization", f"Bearer {token}")
        for key, value in (headers or {}).items():
            request.add_header(key, value)
        started = time.perf_counter()
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                status, raw = response.status, response.read()
        except urllib.error.HTTPError as exc:
            status, raw = exc.code, exc.read()
        elapsed = time.perf_counter() - started
        try:
            parsed = json.loads(raw) if raw else None
        except ValueError:
            parsed = raw.decode(errors="replace")[:300]
        return status, parsed, elapsed

    def ok(self, method: str, path: str, body=None, token=None, headers=None,
           expect=(200, 201, 202)):
        """Call and abort the run on an unexpected status (setup steps)."""
        status, parsed, _ = self.call(method, path, body, token, headers)
        if status not in expect:
            raise Abort(f"{method} {path} returned {status}: {parsed}")
        return parsed


# ---------------------------------------------------------------- geometry

def haversine_m(lat1, lon1, lat2, lon2) -> float:
    a = (math.sin(math.radians(lat2 - lat1) / 2) ** 2
         + math.cos(math.radians(lat1)) * math.cos(math.radians(lat2))
         * math.sin(math.radians(lon2 - lon1) / 2) ** 2)
    return EARTH_RADIUS_M * 2 * math.asin(min(1.0, math.sqrt(a)))


def offset(lat, lon, meters, bearing_deg):
    """Point roughly `meters` away; the exact distance is re-measured later."""
    b = math.radians(bearing_deg)
    dlat = meters * math.cos(b) / METERS_PER_DEG_LAT
    dlon = meters * math.sin(b) / (METERS_PER_DEG_LAT * math.cos(math.radians(lat)))
    return round(lat + dlat, 7), round(lon + dlon, 7)


def parse_time(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


# ---------------------------------------------------------------- the run

class MockRace:
    def __init__(self, args, report: Report) -> None:
        self.args = args
        self.r = report
        self.api = Api(args.base_url, args.timeout)
        self.run = secrets.token_hex(3)
        self.lofts: list[dict] = []      # every loft with its owner, coordinates, pigeons
        self.devices: list[dict] = []    # provisioned simulator readers
        self.entries: dict[str, dict] = {}  # entry_id -> pigeon record
        self.release_at: datetime | None = None
        self.clock_skew = timedelta(0)   # server time minus local time
        self.race_id: str | None = None
        self.offline: dict = {}

    # -------------------------------------------------- helpers

    def label(self, text: str) -> str:
        return f"Mock {self.run} {text}"

    def server_now(self) -> datetime:
        return datetime.now(timezone.utc) + self.clock_skew

    def wait_until(self, seconds_after_release: float) -> None:
        target = self.release_at + timedelta(seconds=seconds_after_release)
        delay = (target - self.server_now()).total_seconds()
        if delay > 0:
            print(f"  ... waiting {delay:.0f}s (until {seconds_after_release:.0f}s after release)", flush=True)
            time.sleep(delay)

    def arrival(self, device: dict, ring_uid: str, *, message_id: str | None = None,
                offline_at: datetime | None = None, token: str | None = None):
        body = {"message_id": message_id or str(uuid.uuid4()), "race_id": self.race_id,
                "ring_uid": ring_uid, "adapter_type": "simulator", "protocol": PROTOCOL,
                "capture_mode": "simulated", "offline_buffered": offline_at is not None,
                "device_recorded_at": offline_at.isoformat() if offline_at else None}
        status, parsed, elapsed = self.api.call(
            "POST", f"/devices/{device['id']}/arrivals", body,
            headers={"X-Device-Token": token or device["token"]})
        return status, parsed, elapsed, body

    # -------------------------------------------------- steps

    def connect(self) -> None:
        section("Connect")
        status, health, elapsed = self.api.call("GET", "/health")
        self.r.check("API reachable", status == 200, f"{elapsed:.1f}s (includes any cold start)")
        if status != 200:
            raise Abort(f"/health returned {status}")
        login = self.api.ok("POST", "/auth/login",
                            {"email": self.args.admin_email, "password": self.args.admin_password})
        self.admin = login["access_token"]
        me = self.api.ok("GET", "/auth/me", token=self.admin)
        self.r.check("Admin login", me["role"] in ("chairman", "president"), f"role={me['role']}")

        clubs = self.api.ok("GET", "/clubs", token=self.admin)
        if clubs:
            self.club_id = clubs[0]["id"]
            self.r.info("Club", f"using existing club '{clubs[0]['name']}'")
        elif self.args.create_club:
            club = self.api.ok("POST", "/clubs", {"name": "Mock Test Club"}, token=self.admin)
            self.club_id = club["id"]
            self.r.info("Club", "created 'Mock Test Club' (the single club for this database)")
        else:
            raise Abort("This admin manages no club. Create the club in the dashboard, "
                        "or re-run with --create-club on an empty test database.")

    def setup(self) -> None:
        section(f"Setup (run id {self.run})")
        lat, lon = self.args.release_lat, self.args.release_lon
        burst = self.args.burst_at
        guest_time = burst + 10
        plans = []
        # Normal members: distances chosen so the burst lands at 900-2200 m/min.
        for i in range(self.args.members):
            speed = 900 + (1300 * i / max(1, self.args.members - 1))
            plans.append(("member", f"Member {i + 1}", speed * burst / 60, self.args.pigeons, "normal"))
        for i in range(self.args.guests):
            speed = 1000 + (1000 * i / max(1, self.args.guests - 1))
            plans.append(("guest", f"Guest {i + 1}", speed * guest_time / 60, 1, "normal"))
        # 50 km in under a minute is far above the 3000 m/min maximum: must be flagged.
        plans.append(("member", "Fast Member", 50_000, 1, "fast"))
        # 20 m in ~40 s is ~30 m/min, below the 500 m/min minimum: ranked as below minimum.
        plans.append(("member", "Slow Member", 20, 1, "slow"))

        ring_seq = 0
        for index, (role, name, meters, pigeon_count, kind) in enumerate(plans):
            email = f"mock-{self.run}-{index}@example.com"
            user = self.api.ok("POST", "/participants", {
                "club_id": self.club_id, "full_name": self.label(name), "email": email,
                "password": PASSWORD, "role": role}, token=self.admin)
            loft_lat, loft_lon = offset(lat, lon, meters, (index * 47) % 360)
            loft = self.api.ok("POST", "/lofts", {
                "user_id": user["id"], "name": self.label(f"{name} Loft"),
                "latitude": loft_lat, "longitude": loft_lon}, token=self.admin)
            self.api.ok("POST", f"/lofts/{loft['id']}/verify", token=self.admin)
            record = {"role": role, "kind": kind, "name": name, "email": email,
                      "user_id": user["id"], "loft_id": loft["id"], "lat": loft_lat,
                      "lon": loft_lon, "pigeons": []}
            for _ in range(pigeon_count):
                ring_seq += 1
                pigeon = self.api.ok("POST", "/pigeons", {
                    "loft_id": loft["id"], "official_ring_number": f"MOCK-{self.run}-{ring_seq:03}"},
                    token=self.admin)
                pigeon_record = {"id": pigeon["id"], "ring": pigeon["official_ring_number"],
                                 "loft": record}
                if role == "member":
                    pigeon_record["uid"] = f"MOCK{self.run}{ring_seq:03}".upper()
                    self.api.ok("POST", f"/pigeons/{pigeon['id']}/rfid",
                                {"uid": pigeon_record["uid"]}, token=self.admin)
                record["pigeons"].append(pigeon_record)
            if role == "member":
                device = self.api.ok("POST", "/devices", {
                    "loft_id": loft["id"], "device_identifier": self.label(f"{name} Reader"),
                    "reader_adapter": "simulator", "reader_protocol": PROTOCOL}, token=self.admin)
                provisioned = self.api.ok("POST", f"/devices/{device['id']}/provision",
                                          token=self.admin)
                record["device"] = {"id": device["id"], "token": provisioned["device_token"]}
                self.devices.append(record["device"])
            self.lofts.append(record)
        members = [l for l in self.lofts if l["role"] == "member"]
        self.r.check("Participants, lofts, pigeons and readers created", True,
                     f"{len(members)} member lofts, {len(self.lofts) - len(members)} guest lofts, "
                     f"{sum(len(l['pigeons']) for l in self.lofts)} pigeons, {len(self.devices)} readers")

    def race(self) -> None:
        section("Race")
        lat, lon = self.args.release_lat, self.args.release_lon
        created = datetime.now(timezone.utc)
        release = created + timedelta(minutes=2)
        self.scheduled_end = created + timedelta(minutes=self.args.race_minutes)
        race = self.api.ok("POST", "/races", {
            "club_id": self.club_id, "name": self.label("Race"), "release_latitude": lat,
            "release_longitude": lon, "minimum_speed_mpm": 500, "maximum_speed_mpm": 3000,
            "guest_ranking_mode": "separate", "scheduled_release_at": release.isoformat(),
            "scheduled_end_at": self.scheduled_end.isoformat()}, token=self.admin)
        self.race_id = race["id"]
        self.api.ok("POST", f"/races/{self.race_id}/open", token=self.admin)
        # Once registration is open, a schedule change needs a reason.
        moved = {"scheduled_release_at": (release + timedelta(minutes=1)).isoformat(),
                 "scheduled_end_at": self.scheduled_end.isoformat()}
        no_reason = self.api.call("PUT", f"/races/{self.race_id}/schedule", moved, token=self.admin)[0]
        with_reason = self.api.call("PUT", f"/races/{self.race_id}/schedule",
                                    {**moved, "reason": "Mock race: release moved one minute"}, token=self.admin)[0]
        self.r.check("Reschedule after opening needs a reason", no_reason == 422 and with_reason == 200,
                     f"without reason {no_reason}, with reason {with_reason}")
        for loft in self.lofts:
            method = "QR" if loft["role"] == "guest" else "RFID"
            for pigeon in loft["pigeons"]:
                entry = self.api.ok("POST", f"/races/{self.race_id}/entries",
                                    {"pigeon_id": pigeon["id"], "expected_method": method},
                                    token=self.admin)
                pigeon["entry_id"] = entry["id"]
                pigeon["server_distance"] = entry["distance_meters"]
                self.entries[entry["id"]] = pigeon
        self.r.check("Entries registered", True, f"{len(self.entries)} entries")

        # Distance check: server vs an independent haversine on the coordinates we sent.
        worst = max(abs(p["server_distance"] - haversine_m(lat, lon, p["loft"]["lat"], p["loft"]["lon"]))
                    for p in self.entries.values())
        self.r.check("Race distances match independent calculation", worst < 1.0,
                     f"largest difference {worst:.3f} m")

        for loft in self.lofts:
            if loft["role"] == "guest":
                pigeon = loft["pigeons"][0]
                token = self.api.ok("POST", "/clocking/qr/tokens",
                                    {"entry_id": pigeon["entry_id"]}, token=self.admin)
                pigeon["qr_token"] = token["token"]
                loft["access"] = self.api.ok("POST", "/auth/login", {
                    "email": loft["email"], "password": PASSWORD})["access_token"]

        sent = datetime.now(timezone.utc)
        self.api.ok("POST", f"/races/{self.race_id}/activate", token=self.admin)
        received = datetime.now(timezone.utc)
        live = self.api.ok("GET", f"/races/{self.race_id}/live", token=self.admin)
        self.release_at = parse_time(live["release_at"])
        # Server's release time sits inside our request window; take the midpoint.
        self.clock_skew = self.release_at - (sent + (received - sent) / 2)
        self.r.info("Released", f"{self.release_at.isoformat()} (local clock offset "
                                f"{self.clock_skew.total_seconds():+.2f}s vs server)")

    def arrivals(self) -> None:
        section("Arrivals")
        burst_at = self.args.burst_at
        normal = [l for l in self.lofts if l["role"] == "member" and l["kind"] == "normal"]
        # Hold one pigeon back for the offline test.
        offline_loft = normal[0]
        offline_pigeon = offline_loft["pigeons"][-1]
        burst = [(l, p) for l in normal for p in l["pigeons"] if p is not offline_pigeon]

        # Offline reader: the pigeon is scanned while the reader has no connection.
        self.wait_until(burst_at - 5)
        self.offline = {"pigeon": offline_pigeon, "scanned_at": self.server_now()}
        print("  ... reader offline: pigeon scanned, upload held back", flush=True)

        self.wait_until(burst_at)
        with ThreadPoolExecutor(max_workers=min(32, len(burst))) as pool:
            results = list(pool.map(
                lambda item: (item, self.arrival(item[0]["device"], item[1]["uid"])), burst))
        accepted = [r for r in results if r[1][0] == 202]
        latencies = [r[1][2] for r in results]
        self.r.check("Burst: simultaneous reader arrivals accepted", len(accepted) == len(burst),
                     f"{len(accepted)}/{len(burst)} accepted; latency median "
                     f"{statistics.median(latencies):.2f}s, max {max(latencies):.2f}s")
        for (loft, pigeon), (status, parsed, _, body) in results:
            if status != 202:
                self.r.check(f"Burst arrival {pigeon['ring']}", False, f"{status}: {parsed}")
            else:
                pigeon["event_id"] = parsed["event_id"]
                pigeon["message"] = body

        # Replay: the same message again must not create a second arrival.
        loft, pigeon = burst[0]
        replay = self.arrival(loft["device"], pigeon["uid"], message_id=pigeon["message"]["message_id"])
        self.r.check("Replay of the same reader message is deduplicated",
                     replay[0] == 202 and replay[1].get("duplicate_request") is True
                     and replay[1].get("event_id") == pigeon["event_id"], f"status {replay[0]}")
        other = burst[1][1]
        reuse = self.arrival(loft["device"], other["uid"], message_id=pigeon["message"]["message_id"])
        self.r.check("Reused message ID with different content is refused", reuse[0] == 409,
                     f"status {reuse[0]}")

        # Fast and slow pigeons.
        for kind in ("fast", "slow"):
            loft = next(l for l in self.lofts if l["kind"] == kind)
            pigeon = loft["pigeons"][0]
            status, parsed, _, _ = self.arrival(loft["device"], pigeon["uid"])
            self.r.check(f"{kind.capitalize()} pigeon arrival accepted for review", status == 202,
                         f"status {status}")
            pigeon["event_id"] = (parsed or {}).get("event_id")

        # Guests: two QR scans and one mobile manual claim.
        self.wait_until(burst_at + 10)
        guests = [l for l in self.lofts if l["role"] == "guest"]
        for index, loft in enumerate(guests):
            pigeon = loft["pigeons"][0]
            key = str(uuid.uuid4())
            if index == len(guests) - 1:
                path, body = "/clocking/manual/arrivals", {
                    "entry_id": pigeon["entry_id"], "token": pigeon["qr_token"],
                    "idempotency_key": key, "channel": "mobile"}
            else:
                path, body = "/clocking/qr/scans", {
                    "entry_id": pigeon["entry_id"], "token": pigeon["qr_token"],
                    "idempotency_key": key, "capture_source": "web_camera"}
            status, parsed, _ = self.api.call("POST", path, body, token=loft["access"])
            channel = "mobile claim" if "manual" in path else "QR scan"
            self.r.check(f"Guest {channel} accepted ({loft['name']})", status == 202,
                         f"status {status}")
            pigeon["event_id"] = (parsed or {}).get("event_id")
            if index == 0:
                again = self.api.call("POST", path, body, token=loft["access"])
                self.r.check("Repeated guest submission is deduplicated",
                             again[0] == 202 and again[1].get("duplicate_request") is True,
                             f"status {again[0]}")

        # The offline reader reconnects and uploads its buffered scan.
        self.wait_until(burst_at + self.args.offline_delay)
        status, parsed, _, _ = self.arrival(offline_loft["device"], offline_pigeon["uid"],
                                            offline_at=self.offline["scanned_at"])
        self.r.check("Offline-buffered arrival accepted after reconnect", status == 202,
                     f"status {status}")
        offline_pigeon["event_id"] = (parsed or {}).get("event_id")

    def security(self) -> None:
        section("Security checks")
        normal = [l for l in self.lofts if l["role"] == "member" and l["kind"] == "normal"]
        guests = [l for l in self.lofts if l["role"] == "guest"]
        a, b = normal[0], normal[1]
        status = self.arrival(a["device"], a["pigeons"][0]["uid"], token="wrong-" + "x" * 40)[0]
        self.r.check("Reader with a wrong token is refused", status == 401, f"status {status}")
        status = self.arrival(a["device"], b["pigeons"][0]["uid"])[0]
        self.r.check("Reader cannot clock a pigeon from another loft", status == 404, f"status {status}")
        if len(guests) >= 2:
            g1, g2 = guests[0], guests[1]
            status = self.api.call("POST", "/clocking/qr/scans", {
                "entry_id": g2["pigeons"][0]["entry_id"], "token": g2["pigeons"][0]["qr_token"],
                "idempotency_key": str(uuid.uuid4())}, token=g1["access"])[0]
            self.r.check("Guest cannot clock another guest's pigeon", status == 403, f"status {status}")
        status = self.api.call("GET", "/races", token=guests[0]["access"])[0]
        self.r.check("Guest cannot use admin endpoints", status == 403, f"status {status}")
        member_token = self.api.ok("POST", "/auth/login", {"email": a["email"], "password": PASSWORD})
        status = self.api.call("POST", "/clocking/qr/scans", {
            "entry_id": guests[0]["pigeons"][0]["entry_id"], "token": "x" * 40,
            "idempotency_key": str(uuid.uuid4())}, token=member_token["access_token"])[0]
        self.r.check("Member account cannot submit guest QR scans", status == 403, f"status {status}")
        status = self.api.call("GET", f"/races/{self.race_id}/live")[0]
        self.r.check("Race data requires sign-in", status == 401, f"status {status}")

    def review(self) -> None:
        section("Review")
        events = self.api.ok("GET", f"/clocking/events?race_id={self.race_id}", token=self.admin)
        by_id = {e["id"]: e for e in events}
        fast = next(l for l in self.lofts if l["kind"] == "fast")["pigeons"][0]
        fast_flags = by_id.get(fast.get("event_id"), {}).get("blocking_flags") or []
        self.r.check("Too-fast arrival is flagged", "speed_above_maximum" in fast_flags,
                     f"flags={fast_flags}")
        offline_event = by_id.get(self.offline["pigeon"].get("event_id"), {})
        self.r.check("Offline arrival is marked as buffered evidence",
                     "buffered_evidence" in (offline_event.get("validation_warnings") or []),
                     f"warnings={offline_event.get('validation_warnings')}")
        if offline_event:
            gap = (parse_time(offline_event["recorded_at"]) - self.offline["scanned_at"]).total_seconds()
            self.offline["gap"] = gap
            self.r.info("Offline timing gap",
                        f"reader scanned at {self.offline['scanned_at']:%H:%M:%S}, server recorded "
                        f"{parse_time(offline_event['recorded_at']):%H:%M:%S}: the pigeon is timed "
                        f"{gap:.0f}s late (server receipt time is used)")
        approved = rejected = 0
        for event in events:
            if event["status"] != "pending":
                continue
            flagged = bool(event["blocking_flags"])
            status, parsed, _ = self.api.call("POST", f"/clocking/events/{event['id']}/review", {
                "decision": "reject" if flagged else "approve",
                "reason": ("Mock race: flagged " + ",".join(event["blocking_flags"])) if flagged
                          else "Mock race automated approval"}, token=self.admin)
            if status != 200:
                self.r.check(f"Review event {event['id']}", False, f"{status}: {parsed}")
            elif flagged:
                rejected += 1
            else:
                approved += 1
        self.r.check("Events reviewed", approved + rejected == len(events),
                     f"{approved} approved, {rejected} rejected of {len(events)}")

    def results(self) -> None:
        section("Results")
        board = self.api.ok("GET", f"/races/{self.race_id}/leaderboard-preview", token=self.admin)
        rows = board["entries"]
        expected = {p["entry_id"] for p in self.entries.values()
                    if p.get("event_id") and p["loft"]["kind"] != "fast"}
        got = {r["entry_id"] for r in rows}
        self.r.check("Every approved arrival appears exactly once", got == expected and len(rows) == len(got),
                     f"{len(rows)} rows, expected {len(expected)}")
        fast = next(l for l in self.lofts if l["kind"] == "fast")["pigeons"][0]
        self.r.check("Rejected too-fast pigeon is excluded", fast["entry_id"] not in got)

        lat, lon = self.args.release_lat, self.args.release_lon
        worst = 0.0
        for row in rows:
            pigeon = self.entries[row["entry_id"]]
            meters = haversine_m(lat, lon, pigeon["loft"]["lat"], pigeon["loft"]["lon"])
            seconds = (parse_time(row["arrival_at"]) - self.release_at).total_seconds()
            mine = meters / (seconds / 60)
            worst = max(worst, abs(mine - row["speed_mpm"]) / mine)
            pigeon["speed"] = row["speed_mpm"]
        self.r.check("Speeds match independent calculation", worst < 0.001,
                     f"largest difference {worst * 100:.4f}%")

        slow = next(l for l in self.lofts if l["kind"] == "slow")["pigeons"][0]
        slow_row = next((r for r in rows if r["entry_id"] == slow["entry_id"]), None)
        self.r.check("Below-minimum pigeon is shown but not ranked",
                     slow_row is not None and slow_row["qualifying_status"] == "below_minimum"
                     and slow_row["rank"] is None,
                     f"{slow_row and slow_row['qualifying_status']}, rank={slow_row and slow_row['rank']}")

        ranking_ok = True
        for board_name in ("member", "guest"):
            ranked = [r for r in rows if r["leaderboard"] == board_name and r["rank"] is not None]
            ranked.sort(key=lambda r: r["rank"])
            speeds = [r["speed_mpm"] for r in ranked]
            ranking_ok &= speeds == sorted(speeds, reverse=True)
            ranking_ok &= all(r["clocking_method"] == ("QR" if board_name == "guest" else "RFID")
                              for r in ranked)
        self.r.check("Separate member and guest leaderboards ranked fastest first", ranking_ok)

        print("\n  Leaderboard preview:")
        print(f"  {'board':7} {'rank':>4}  {'ring':18} {'owner':22} {'m/min':>9}  status")
        for row in rows:
            pigeon = self.entries[row["entry_id"]]
            print(f"  {row['leaderboard']:7} {row['rank'] if row['rank'] else '-':>4}  {pigeon['ring']:18} "
                  f"{pigeon['loft']['name']:22} {row['speed_mpm']:9.1f}  {row['qualifying_status']}")

    def close(self) -> None:
        section("Close")
        early = self.api.call("POST", f"/races/{self.race_id}/close", token=self.admin)
        self.r.check("Early close refused while a pigeon has not arrived", early[0] == 409,
                     f"status {early[0]}")
        schedule = self.api.ok("GET", f"/races/{self.race_id}/schedule", token=self.admin)
        current_end = parse_time(schedule["scheduled_end_at"])
        body = lambda end, reason: {"scheduled_release_at": schedule["scheduled_release_at"],
                                    "scheduled_end_at": end.isoformat(), "reason": reason}
        shorter = self.api.call("PUT", f"/races/{self.race_id}/schedule",
                                body(current_end - timedelta(seconds=30), "Mock race: try to shorten"), token=self.admin)[0]
        longer = self.api.call("PUT", f"/races/{self.race_id}/schedule",
                               body(current_end + timedelta(seconds=30), "Mock race: extend thirty seconds"), token=self.admin)[0]
        self.r.check("During the race the end can be extended but not shortened",
                     shorter == 409 and longer == 200, f"shorten {shorter}, extend {longer}")
        self.scheduled_end = current_end + timedelta(seconds=30)
        wait = (self.scheduled_end - self.server_now()).total_seconds() + 3
        if wait > 0:
            print(f"  ... waiting {wait:.0f}s for the scheduled race end", flush=True)
            time.sleep(wait)
        live = self.api.ok("GET", f"/races/{self.race_id}/live", token=self.admin)
        self.r.check("Race closed automatically at the scheduled end", live["race_status"] == "closed",
                     f"status {live['race_status']}")
        loft = next(l for l in self.lofts if l["role"] == "member" and l["kind"] == "normal")
        late = self.arrival(loft["device"], loft["pigeons"][0]["uid"])[0]
        self.r.check("Arrival after the race end is refused", late == 409, f"status {late}")
        final = self.api.call("POST", f"/races/{self.race_id}/finalize", token=self.admin)
        self.r.info("Official finalization",
                    "disabled by design (409), as expected" if final[0] == 409
                    else f"unexpected status {final[0]}: {final[1]}")

    def cleanup(self) -> None:
        revoked = sum(self.api.call("POST", f"/devices/{d['id']}/revoke", token=self.admin)[0] == 200
                      for d in self.devices)
        if self.devices:
            print(f"\n  Revoked {revoked}/{len(self.devices)} mock reader tokens.")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("base_url", help="API base URL, e.g. https://your-test-api.onrender.com")
    parser.add_argument("--admin-email", default=os.getenv("MOCK_ADMIN_EMAIL"))
    parser.add_argument("--admin-password", default=os.getenv("MOCK_ADMIN_PASSWORD"))
    parser.add_argument("--create-club", action="store_true",
                        help="create the club if none exists (empty test databases only)")
    parser.add_argument("--members", type=int, default=4, help="normal member lofts (min 2)")
    parser.add_argument("--pigeons", type=int, default=3, help="pigeons per member loft")
    parser.add_argument("--guests", type=int, default=3, help="guest lofts (min 2)")
    parser.add_argument("--burst-at", type=float, default=40,
                        help="seconds after release when the arrival burst happens")
    parser.add_argument("--offline-delay", type=float, default=20,
                        help="seconds the offline reader stays disconnected after the burst")
    parser.add_argument("--race-minutes", type=float, default=6,
                        help="scheduled race end, minutes after the race is created; the run waits for it")
    parser.add_argument("--release-lat", type=float, default=9.7860)
    parser.add_argument("--release-lon", type=float, default=125.4890)
    parser.add_argument("--timeout", type=float, default=90,
                        help="per-request timeout; allows for a sleeping free-tier host")
    args = parser.parse_args()
    if args.members < 2 or args.guests < 2 or args.pigeons < 1:
        parser.error("use at least 2 members, 2 guests and 1 pigeon per loft")
    if not args.admin_email:
        args.admin_email = input("Admin email: ").strip()
    if not args.admin_password:
        args.admin_password = getpass.getpass("Admin password: ")

    report = Report()
    race = MockRace(args, report)
    print(f"Mock race against {args.base_url}")
    try:
        race.connect()
        race.setup()
        race.race()
        race.arrivals()
        race.security()
        race.review()
        race.results()
        race.close()
    except Abort as exc:
        report.check("Run completed", False, str(exc))
    except (urllib.error.URLError, TimeoutError) as exc:
        report.check("Run completed", False, f"network error: {exc}")
    finally:
        if race.devices:
            race.cleanup()

    passed = sum(1 for s, _, _ in report.rows if s == "PASS")
    print(f"\n== Summary: {passed} passed, {report.failures} failed"
          + (f"  (race '{race.label('Race')}')" if race.race_id else ""))
    return 1 if report.failures else 0


if __name__ == "__main__":
    sys.exit(main())
