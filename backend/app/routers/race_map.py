"""Race map, podium, loft profiles and loft photos.

Club administrators and club members can see every loft taking part in their
club's races: loft name, owner, saved coordinates and how those coordinates
were captured. Guests have no access. Members never see simulated evidence,
matching the member standings. All timing stays provisional; nothing here
creates or certifies an official result.
"""
import io
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.concurrency import run_in_threadpool
from PIL import Image, ImageOps, UnidentifiedImageError
from sqlalchemy import text
from sqlalchemy.orm import Session

from ..auth import current_user
from ..club_access import check_loft_admin, check_race_admin, race_viewer_role
from ..database import get_db
from ..rate_limits import consume
from .results_preview import live_snapshot
from ..race_schedule import close_expired_races

router = APIRouter(tags=["race-map"])

ADMIN_ROLES = ("chairman", "president")
PODIUM_PLACES = 3
HISTORY_LIMIT = 20
PHOTO_MAX_UPLOAD_BYTES = 10_000_000
PHOTO_MAX_EDGE = 1280
PHOTO_TYPES = {"image/jpeg": "JPEG", "image/png": "PNG", "image/webp": "WEBP"}
# Refuse decompression bombs: a small file that expands to a huge bitmap. Pillow only raises
# above twice this value, so normalized_jpeg also checks the size itself before decoding.
PHOTO_MAX_PIXELS = 50_000_000
Image.MAX_IMAGE_PIXELS = PHOTO_MAX_PIXELS


# ---------------------------------------------------------------- access

def race_viewer(db: Session, actor: dict, race_id: UUID) -> bool:
    """Allow club admins and club members; return whether simulated evidence is shown."""
    if actor["role_code"] in ADMIN_ROLES:
        check_race_admin(db, actor, race_id)
        return True
    if actor["role_code"] != "member":
        raise HTTPException(403, "Member or administrator account required")
    race_viewer_role(db, actor, race_id, guests=False)
    return False


def loft_viewer(db: Session, actor: dict, loft_id: UUID) -> bool:
    """Allow club admins, the owner and members sharing a club with the owner."""
    owner = db.execute(text("SELECT user_id FROM lofts WHERE id=:id"),
                       {"id": loft_id}).scalar_one_or_none()
    if owner is None:
        raise HTTPException(404, "Loft not found")
    if actor["role_code"] in ADMIN_ROLES:
        check_loft_admin(db, actor, loft_id)
        return True
    if actor["role_code"] != "member":
        raise HTTPException(403, "Member or administrator account required")
    if owner == actor["id"]:
        return False
    shared = db.execute(text("""
        SELECT EXISTS(SELECT 1 FROM club_memberships a JOIN club_memberships o ON o.club_id=a.club_id
                      WHERE a.user_id=:actor AND a.club_role='member' AND o.user_id=:owner)
    """), {"actor": actor["id"], "owner": owner}).scalar()
    if not shared:
        raise HTTPException(404, "Loft not found")
    return False


def photo_editor(db: Session, actor: dict, loft_id: UUID) -> None:
    """Club admins manage any club loft's photo; members only their own."""
    owner = db.execute(text("SELECT user_id FROM lofts WHERE id=:id"),
                       {"id": loft_id}).scalar_one_or_none()
    if owner is None:
        raise HTTPException(404, "Loft not found")
    if actor["role_code"] in ADMIN_ROLES:
        check_loft_admin(db, actor, loft_id)
    elif actor["role_code"] != "member" or owner != actor["id"]:
        raise HTTPException(403, "Only the loft owner or a club administrator can change this photo")


def can_edit_photo(db: Session, actor: dict, loft_id: UUID) -> bool:
    try:
        photo_editor(db, actor, loft_id)
        return True
    except HTTPException:
        return False


# ---------------------------------------------------------------- podium

def podium(snapshot: dict) -> dict:
    """Top three ranked entries per leaderboard, plus the overall leader."""
    boards: dict[str, list] = {}
    for row in snapshot["entries"]:
        if row["rank"] is not None and row["rank"] <= PODIUM_PLACES:
            boards.setdefault(row["leaderboard"], []).append({
                "rank": row["rank"], "entry_id": row["entry_id"],
                "official_ring_number": row["official_ring_number"],
                "owner_name": row["owner_name"], "loft_id": row["loft_id"],
                "loft_name": row["loft_name"], "display_speed": row["display_speed"],
                "speed_mpm": row["speed_mpm"], "arrival_at": row["arrival_at"],
                "distance_meters": row["distance_meters"],
                "simulated": row["capture_mode"] == "simulated"})
    for rows in boards.values():
        rows.sort(key=lambda row: (row["rank"], row["arrival_at"], str(row["entry_id"])))
    # Members compete on the member (or combined) board; guests rank separately.
    main = boards.get("combined") or boards.get("member") or []
    final = snapshot["race_status"] in ("closed", "finalized")
    leader = main[0] if main and main[0]["rank"] == 1 else None
    return {"boards": boards, "leader": leader, "race_finished": final,
            "leader_label": "Winner" if final else "Leading now"}


# ---------------------------------------------------------------- endpoints

@router.get("/races/{race_id}/map")
def race_map(race_id: UUID, actor: dict = Depends(current_user), db: Session = Depends(get_db)):
    include_simulated = race_viewer(db, actor, race_id)
    close_expired_races(race_id)
    race = db.execute(text("""
        SELECT id,name,status,release_latitude,release_longitude,actual_release_at,
               display_speed_unit,guest_ranking_mode FROM races WHERE id=:id
    """), {"id": race_id}).mappings().one()
    snapshot = live_snapshot(db, race_id, include_simulated=include_simulated)
    entries = db.execute(text("""
        SELECT e.id AS entry_id,e.loft_id,e.loft_latitude,e.loft_longitude,e.distance_meters,
               l.name AS loft_name,u.full_name AS owner_name,l.address,
               l.verified_at IS NOT NULL AS verified,l.coordinate_source,l.gps_accuracy_m,
               EXISTS(SELECT 1 FROM loft_photos ph WHERE ph.loft_id=l.id) AS has_photo
        FROM race_entries e JOIN lofts l ON l.id=e.loft_id JOIN users u ON u.id=l.user_id
        WHERE e.race_id=:race AND e.status='registered'
        ORDER BY e.registered_at,e.id LIMIT 5000
    """), {"race": race_id}).mappings().all()
    results = {row["entry_id"]: row for row in snapshot["entries"]}
    lofts: dict = {}
    for entry in entries:
        loft = lofts.setdefault(entry["loft_id"], {
            "loft_id": entry["loft_id"], "loft_name": entry["loft_name"],
            "owner_name": entry["owner_name"], "address": entry["address"],
            # Race coordinates are the snapshot taken at registration.
            "latitude": float(entry["loft_latitude"]), "longitude": float(entry["loft_longitude"]),
            "distance_meters": float(entry["distance_meters"]), "verified": entry["verified"],
            "coordinate_source": entry["coordinate_source"],
            "gps_accuracy_m": entry["gps_accuracy_m"], "has_photo": entry["has_photo"],
            "entries": 0, "arrived": 0, "best_rank": None, "best_leaderboard": None,
            "best_speed": None})
        loft["entries"] += 1
        result = results.get(entry["entry_id"])
        if result is None:
            continue
        loft["arrived"] += 1
        if result["rank"] is not None and (loft["best_rank"] is None or result["rank"] < loft["best_rank"]):
            loft["best_rank"], loft["best_leaderboard"] = result["rank"], result["leaderboard"]
        if loft["best_speed"] is None or result["display_speed"] > loft["best_speed"]:
            loft["best_speed"] = result["display_speed"]
    return {
        "race": {"id": race["id"], "name": race["name"], "status": race["status"],
                 "release_latitude": float(race["release_latitude"]),
                 "release_longitude": float(race["release_longitude"]),
                 "release_at": race["actual_release_at"], "speed_unit": race["display_speed_unit"],
                 "ranking_mode": race["guest_ranking_mode"], "schedule": snapshot["schedule"]},
        "lofts": list(lofts.values()),
        "podium": podium(snapshot),
        "includes_simulated": include_simulated,
        "official": False,
        "note": "Provisional standings from server-receipt timing; not official results.",
    }


@router.get("/lofts/{loft_id}/profile")
def loft_profile(loft_id: UUID, race_id: UUID | None = None,
                 actor: dict = Depends(current_user), db: Session = Depends(get_db)):
    include_simulated = loft_viewer(db, actor, loft_id)
    loft = db.execute(text("""
        SELECT l.id,l.name,l.user_id,u.full_name AS owner_name,l.address,l.latitude,l.longitude,
               l.coordinate_source,l.gps_accuracy_m,l.gps_captured_at,l.verified_at,
               ph.updated_at AS photo_updated_at
        FROM lofts l JOIN users u ON u.id=l.user_id
        LEFT JOIN loft_photos ph ON ph.loft_id=l.id WHERE l.id=:id
    """), {"id": loft_id}).mappings().one()
    profile = {
        "loft_id": loft["id"], "loft_name": loft["name"], "owner_name": loft["owner_name"],
        "address": loft["address"], "latitude": float(loft["latitude"]),
        "longitude": float(loft["longitude"]), "coordinate_source": loft["coordinate_source"],
        "gps_accuracy_m": loft["gps_accuracy_m"], "gps_captured_at": loft["gps_captured_at"],
        "verified": loft["verified_at"] is not None, "verified_at": loft["verified_at"],
        "has_photo": loft["photo_updated_at"] is not None,
        "photo_updated_at": loft["photo_updated_at"],
        "can_edit_photo": can_edit_photo(db, actor, loft_id),
        "is_own_loft": loft["user_id"] == actor["id"],
    }

    # Races this viewer may see in which the loft had entries, newest first.
    races = db.execute(text("""
        SELECT DISTINCT r.id,r.name,r.status,r.actual_release_at,r.created_at,r.display_speed_unit
        FROM races r JOIN race_entries e ON e.race_id=r.id
        WHERE e.loft_id=:loft AND e.status='registered' AND r.actual_release_at IS NOT NULL
          AND CASE WHEN :admin THEN
                (r.club_id IS NULL AND r.created_by=:actor)
                OR EXISTS(SELECT 1 FROM club_memberships m WHERE m.club_id=r.club_id
                          AND m.user_id=:actor AND m.club_role='admin')
              ELSE
                EXISTS(SELECT 1 FROM club_memberships m WHERE m.club_id=r.club_id
                       AND m.user_id=:actor AND m.club_role='member')
                OR (r.club_id IS NULL AND EXISTS(SELECT 1 FROM race_entries own
                    JOIN lofts ol ON ol.id=own.loft_id WHERE own.race_id=r.id AND ol.user_id=:actor))
              END
        ORDER BY r.actual_release_at DESC,r.created_at DESC LIMIT :limit
    """), {"loft": loft_id, "actor": actor["id"], "admin": actor["role_code"] in ADMIN_ROLES,
           "limit": HISTORY_LIMIT}).mappings().all()
    history, selected = [], None
    for race in races:
        snapshot = live_snapshot(db, race["id"], include_simulated=include_simulated)
        rows = [row for row in snapshot["entries"] if row["loft_id"] == loft_id]
        ranks = [row["rank"] for row in rows if row["rank"] is not None
                 and row["leaderboard"] in ("member", "combined")]
        entered = db.execute(text("""SELECT count(*) FROM race_entries
            WHERE race_id=:race AND loft_id=:loft AND status='registered'"""),
            {"race": race["id"], "loft": loft_id}).scalar_one()
        history.append({
            "race_id": race["id"], "race_name": race["name"], "status": race["status"],
            "release_at": race["actual_release_at"], "speed_unit": race["display_speed_unit"],
            "entries": entered, "arrived": len(rows),
            "best_rank": min(ranks) if ranks else None,
            "best_speed": max((row["display_speed"] for row in rows), default=None),
            "top_three": sum(1 for rank in ranks if rank <= PODIUM_PLACES),
            "won": 1 in ranks})
        if race["id"] == race_id:
            selected = (race, snapshot, rows)

    if race_id is not None and selected is None:
        # Not released yet, or not visible: still list the loft's pigeons when allowed.
        try:
            race_viewer(db, actor, race_id)
            race = db.execute(text("""SELECT id,name,status,actual_release_at,display_speed_unit
                FROM races WHERE id=:id"""), {"id": race_id}).mappings().first()
            if race is not None:
                selected = (race, None, [])
        except HTTPException:
            selected = None
    if selected is not None:
        race, snapshot, rows = selected
        by_entry = {row["entry_id"]: row for row in rows}
        pigeons = db.execute(text("""
            SELECT e.id AS entry_id,p.official_ring_number,p.name,e.distance_meters
            FROM race_entries e JOIN pigeons p ON p.id=e.pigeon_id
            WHERE e.race_id=:race AND e.loft_id=:loft AND e.status='registered'
            ORDER BY p.official_ring_number LIMIT 500
        """), {"race": race["id"], "loft": loft_id}).mappings().all()
        profile["race"] = {
            "race_id": race["id"], "race_name": race["name"], "status": race["status"],
            "speed_unit": race["display_speed_unit"],
            "distance_meters": float(pigeons[0]["distance_meters"]) if pigeons else None,
            "pigeons": [{
                "official_ring_number": p["official_ring_number"], "name": p["name"],
                "arrived": p["entry_id"] in by_entry,
                "arrival_at": by_entry.get(p["entry_id"], {}).get("arrival_at"),
                "display_speed": by_entry.get(p["entry_id"], {}).get("display_speed"),
                "rank": by_entry.get(p["entry_id"], {}).get("rank"),
                "leaderboard": by_entry.get(p["entry_id"], {}).get("leaderboard"),
                "qualifying_status": by_entry.get(p["entry_id"], {}).get("qualifying_status"),
                "simulated": by_entry.get(p["entry_id"], {}).get("capture_mode") == "simulated",
            } for p in sorted(pigeons, key=lambda p: (
                by_entry.get(p["entry_id"], {}).get("rank") or 10**9,
                p["entry_id"] not in by_entry, p["official_ring_number"]))]}
    profile["history"] = history
    profile["summary"] = {
        "races": len(history), "wins": sum(1 for race in history if race["won"]),
        "top_three_finishes": sum(race["top_three"] for race in history),
        "best_rank": min((race["best_rank"] for race in history if race["best_rank"]), default=None)}
    profile["official"] = False
    return profile


@router.get("/lofts/{loft_id}/photo")
def get_loft_photo(loft_id: UUID, actor: dict = Depends(current_user), db: Session = Depends(get_db)):
    loft_viewer(db, actor, loft_id)
    data = db.execute(text("SELECT data FROM loft_photos WHERE loft_id=:id"),
                      {"id": loft_id}).scalar_one_or_none()
    if data is None:
        raise HTTPException(404, "No photo for this loft")
    return Response(bytes(data), media_type="image/jpeg",
                    headers={"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"})


def normalized_jpeg(raw: bytes, declared_format: str) -> tuple[bytes, int, int]:
    """Re-encode to a bounded JPEG; drops EXIF, including any embedded GPS position.

    CPU-heavy: call it from a worker thread (run_in_threadpool), never on the event loop.
    """
    try:
        with Image.open(io.BytesIO(raw)) as source:
            if source.format != declared_format:
                raise HTTPException(415, "File content does not match its image type")
            if source.width * source.height > PHOTO_MAX_PIXELS:
                raise HTTPException(413, f"Photo is larger than {PHOTO_MAX_PIXELS // 1_000_000} megapixels. "
                                         "Use a smaller photo.")
            if source.format == "JPEG":
                # Decode phone photos at a reduced scale: far less CPU and memory for the same result.
                source.draft(None, (PHOTO_MAX_EDGE, PHOTO_MAX_EDGE))
            source.load()
            image = ImageOps.exif_transpose(source)
            image.thumbnail((PHOTO_MAX_EDGE, PHOTO_MAX_EDGE))
            if image.mode in ("RGBA", "LA", "P"):
                image = image.convert("RGBA")
                background = Image.new("RGB", image.size, (255, 255, 255))
                background.paste(image, mask=image.getchannel("A"))
                image = background
            else:
                image = image.convert("RGB")
            output = io.BytesIO()
            image.save(output, format="JPEG", quality=82, optimize=True)
            return output.getvalue(), image.width, image.height
    except HTTPException:
        raise
    except (UnidentifiedImageError, Image.DecompressionBombError, OSError, ValueError, SyntaxError) as exc:
        raise HTTPException(422, "The photo could not be read. Use a JPEG, PNG or WebP image.") from exc


# Photo uploads are async only so the body can be streamed. The server runs one process, and
# arrival time is the moment a request is handled, so every database call and the image
# decoding run in a worker thread: a photo must never hold up an arrival scan.

def photo_format(request: Request) -> str:
    """Check the declared type and size before anything else; returns the Pillow format name."""
    content_type = (request.headers.get("content-type") or "").split(";")[0].strip().lower()
    if content_type not in PHOTO_TYPES:
        raise HTTPException(415, "Upload a JPEG, PNG or WebP image")
    declared = request.headers.get("content-length")
    if declared and declared.isdigit() and int(declared) > PHOTO_MAX_UPLOAD_BYTES:
        raise HTTPException(413, "Photo is larger than 10 MB")
    return PHOTO_TYPES[content_type]


async def read_photo(request: Request) -> bytes:
    """Stream the body with a hard cap. Call only after the uploader has been authorized."""
    body = bytearray()
    async for chunk in request.stream():
        body.extend(chunk)
        if len(body) > PHOTO_MAX_UPLOAD_BYTES:
            raise HTTPException(413, "Photo is larger than 10 MB")
    if not body:
        raise HTTPException(422, "Photo is empty")
    return bytes(body)


def authorize_loft_photo(db: Session, actor: dict, loft_id: UUID) -> None:
    try:
        photo_editor(db, actor, loft_id)
    finally:
        db.rollback()
    consume("loft_photo_account", actor["id"], 20)


@router.put("/lofts/{loft_id}/photo")
async def put_loft_photo(loft_id: UUID, request: Request,
                         actor: dict = Depends(current_user), db: Session = Depends(get_db)):
    declared_format = photo_format(request)
    await run_in_threadpool(authorize_loft_photo, db, actor, loft_id)
    raw = await read_photo(request)
    return await run_in_threadpool(store_loft_photo, db, actor, loft_id, raw, declared_format)


def store_loft_photo(db: Session, actor: dict, loft_id: UUID, raw: bytes, declared_format: str) -> dict:
    data, width, height = normalized_jpeg(raw, declared_format)
    with db.begin():
        db.execute(text("""
            INSERT INTO loft_photos(loft_id,content_type,data,width,height,uploaded_by)
            VALUES (:loft,'image/jpeg',:data,:width,:height,:actor)
            ON CONFLICT(loft_id) DO UPDATE SET data=excluded.data,width=excluded.width,
                height=excluded.height,uploaded_by=excluded.uploaded_by,updated_at=now()
        """), {"loft": loft_id, "data": data, "width": width, "height": height, "actor": actor["id"]})
        db.execute(text("""INSERT INTO audit_logs(actor_id,action,entity_type,entity_id)
            VALUES (:actor,'loft.photo_updated','loft',:id)"""), {"actor": actor["id"], "id": loft_id})
    return {"loft_id": loft_id, "has_photo": True, "width": width, "height": height,
            "bytes": len(data)}


@router.delete("/lofts/{loft_id}/photo")
def delete_loft_photo(loft_id: UUID, actor: dict = Depends(current_user), db: Session = Depends(get_db)):
    with db.begin():
        photo_editor(db, actor, loft_id)
        removed = db.execute(text("DELETE FROM loft_photos WHERE loft_id=:id RETURNING loft_id"),
                             {"id": loft_id}).scalar_one_or_none()
        if removed is None:
            raise HTTPException(404, "No photo for this loft")
        db.execute(text("""INSERT INTO audit_logs(actor_id,action,entity_type,entity_id)
            VALUES (:actor,'loft.photo_removed','loft',:id)"""), {"actor": actor["id"], "id": loft_id})
    return {"loft_id": loft_id, "has_photo": False}
