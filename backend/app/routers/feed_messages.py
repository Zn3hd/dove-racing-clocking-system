"""Race feed and direct messages.

Race feed: comments from the race club's admins, members and guests, plus
automatic notices (registration opened, race started, schedule changed, clocking
closed, winner). Club administrators can hide a comment, with a reason; hidden
comments disappear for everyone else.

Direct messages: private between two people who share a club. Administrators do
not see other people's messages. Nothing here affects timing or results.
"""
from uuid import UUID

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..auth import current_user
from ..club_access import check_race_admin
from ..database import get_db
from ..race_schedule import close_expired_races
from ..rate_limits import consume

router = APIRouter(tags=["feed-and-messages"])

ADMIN_ROLES = ("chairman", "president")
FEED_LIMIT = 200
CONVERSATION_LIMIT = 200


class Post(BaseModel):
    body: str = Field(default="", max_length=1000)
    tag: Literal["checkin", "weather"] | None = None
    parent_id: UUID | None = None


class Hide(BaseModel):
    reason: str = Field(min_length=4, max_length=500)


class Message(BaseModel):
    body: str = Field(min_length=1, max_length=2000)


def post_system(db: Session, race_id, topic: str, body: str) -> None:
    """Automatic race notice. Call inside the caller's transaction."""
    db.execute(text("""INSERT INTO race_feed_posts(race_id,kind,topic,body)
        VALUES (:race,'system',:topic,:body)"""), {"race": race_id, "topic": topic, "body": body[:1000]})


def race_viewer(db: Session, actor: dict, race_id: UUID) -> bool:
    """Club admins, members and guests of the race's club. Returns True for admins."""
    if actor["role_code"] in ADMIN_ROLES:
        try:
            check_race_admin(db, actor, race_id)
            return True
        except HTTPException:
            pass
    allowed = db.execute(text("""SELECT EXISTS(SELECT 1 FROM races r JOIN club_memberships m
        ON m.club_id=r.club_id WHERE r.id=:race AND m.user_id=:actor)"""),
        {"race": race_id, "actor": actor["id"]}).scalar()
    if not allowed:
        raise HTTPException(404, "Race not found")
    return False


def add_finish_notices(db: Session, race_id: UUID) -> None:
    """Closed and winner notices for races that closed at their scheduled end."""
    from .race_map import podium
    from .results_preview import live_snapshot
    status = db.execute(text("SELECT status FROM races WHERE id=:id"), {"id": race_id}).scalar_one()
    if status not in ("closed", "finalized"):
        return
    have = set(db.execute(text("""SELECT topic FROM race_feed_posts WHERE race_id=:id
        AND topic IN ('closed','winner')"""), {"id": race_id}).scalars())
    try:
        with db.begin_nested():
            if "closed" not in have:
                post_system(db, race_id, "closed", "Clocking closed. Results are provisional until the club finalizes them.")
            if "winner" not in have:
                snapshot = live_snapshot(db, race_id, include_simulated=False)
                leader = podium(snapshot)["leader"]
                if leader:
                    post_system(db, race_id, "winner",
                                f"Winner: {leader['official_ring_number']} · {leader['owner_name']} · "
                                f"{leader['display_speed']:.2f} {snapshot['speed_unit']} (provisional)")
        db.commit()
    except IntegrityError:
        db.rollback()  # Another request posted the notices first.


FEED_SELECT = """
    SELECT f.id,f.kind,f.topic,f.tag,f.body,f.created_at,f.hidden_at,f.hidden_reason,f.author_id,f.parent_id,
           u.full_name AS author_name,u.role_code AS author_role,l.id AS author_loft_id,l.name AS author_loft_name,
           EXISTS(SELECT 1 FROM loft_photos lp WHERE lp.loft_id=l.id) AS author_loft_photo,
           EXISTS(SELECT 1 FROM race_feed_photos ph WHERE ph.post_id=f.id) AS has_photo,
           (SELECT count(*) FROM race_feed_reactions r WHERE r.post_id=f.id) AS like_count,
           EXISTS(SELECT 1 FROM race_feed_reactions r WHERE r.post_id=f.id AND r.user_id=:actor) AS liked
    FROM race_feed_posts f LEFT JOIN users u ON u.id=f.author_id LEFT JOIN lofts l ON l.user_id=f.author_id
"""


def post_view(r, actor: dict, admin: bool) -> dict:
    comment = r["kind"] == "comment"
    return {
        "id": r["id"], "kind": r["kind"], "topic": r["topic"], "tag": r["tag"], "body": r["body"],
        "created_at": r["created_at"], "parent_id": r["parent_id"],
        "author": ({"id": r["author_id"], "name": r["author_name"], "role": r["author_role"],
                    "loft_id": r["author_loft_id"], "loft_name": r["author_loft_name"],
                    "loft_has_photo": r["author_loft_photo"]} if comment and r["author_id"] else None),
        "has_photo": r["has_photo"], "like_count": r["like_count"], "liked": r["liked"],
        "mine": r["author_id"] == actor["id"], "hidden": r["hidden_at"] is not None,
        **({"hidden_reason": r["hidden_reason"]} if admin else {}),
    }


@router.get("/races/{race_id}/feed")
def race_feed(race_id: UUID, actor: dict = Depends(current_user), db: Session = Depends(get_db)):
    """Newest first: posts and notices, each with likes, reply count and the latest replies."""
    admin = race_viewer(db, actor, race_id)
    db.rollback()
    close_expired_races(race_id)
    add_finish_notices(db, race_id)
    params = {"race": race_id, "admin": admin, "actor": actor["id"], "limit": FEED_LIMIT}
    posts = db.execute(text(FEED_SELECT + """
        WHERE f.race_id=:race AND f.parent_id IS NULL AND (:admin OR f.hidden_at IS NULL)
        ORDER BY f.created_at DESC,f.id DESC LIMIT :limit"""), params).mappings().all()
    ids = [p["id"] for p in posts]
    replies, counts = {}, {}
    if ids:
        rows = db.execute(text("SELECT * FROM (" + FEED_SELECT + """
            WHERE f.parent_id = ANY(:ids) AND (:admin OR f.hidden_at IS NULL)) r
            ORDER BY r.created_at,r.id"""), {**params, "ids": ids}).mappings().all()
        for row in rows:
            counts[row["parent_id"]] = counts.get(row["parent_id"], 0) + 1
            replies.setdefault(row["parent_id"], []).append(post_view(row, actor, admin))
    return {"race_id": race_id, "can_moderate": admin, "posts": [{
        **post_view(p, actor, admin), "reply_count": counts.get(p["id"], 0),
        "replies": replies.get(p["id"], [])[-2:]} for p in posts]}


@router.get("/races/{race_id}/feed/{post_id}/replies")
def post_replies(race_id: UUID, post_id: UUID, actor: dict = Depends(current_user), db: Session = Depends(get_db)):
    admin = race_viewer(db, actor, race_id)
    rows = db.execute(text(FEED_SELECT + """
        WHERE f.race_id=:race AND f.parent_id=:post AND (:admin OR f.hidden_at IS NULL)
        ORDER BY f.created_at,f.id LIMIT 500"""),
        {"race": race_id, "post": post_id, "admin": admin, "actor": actor["id"]}).mappings().all()
    return {"post_id": post_id, "replies": [post_view(r, actor, admin) for r in rows]}


@router.post("/races/{race_id}/feed", status_code=201)
def post_comment(race_id: UUID, payload: Post, actor: dict = Depends(current_user), db: Session = Depends(get_db)):
    body = payload.body.strip()
    race_viewer(db, actor, race_id)
    if payload.parent_id is not None:
        if payload.tag:
            raise HTTPException(422, "Replies cannot be tagged")
        parent = db.execute(text("""SELECT parent_id,hidden_at FROM race_feed_posts
            WHERE id=:id AND race_id=:race"""), {"id": payload.parent_id, "race": race_id}).mappings().first()
        if parent is None or parent["hidden_at"] is not None or parent["parent_id"] is not None:
            raise HTTPException(404, "Post not found")
    if payload.tag == "checkin" and not body:
        loft = db.execute(text("SELECT name FROM lofts WHERE user_id=:id"), {"id": actor["id"]}).scalar_one_or_none()
        body = f"Checked in at {loft}." if loft else "Checked in."
    if not body:
        raise HTTPException(422, "Write something first")
    db.rollback()
    consume("feed_post_account", actor["id"], 10)
    with db.begin():
        post_id = db.execute(text("""INSERT INTO race_feed_posts(race_id,author_id,kind,body,tag,parent_id)
            VALUES (:race,:actor,'comment',:body,:tag,:parent) RETURNING id"""),
            {"race": race_id, "actor": actor["id"], "body": body, "tag": payload.tag,
             "parent": payload.parent_id}).scalar_one()
    return {"id": post_id}


@router.post("/races/{race_id}/feed/{post_id}/like")
def toggle_like(race_id: UUID, post_id: UUID, actor: dict = Depends(current_user), db: Session = Depends(get_db)):
    race_viewer(db, actor, race_id)
    db.rollback()
    with db.begin():
        visible = db.execute(text("""SELECT EXISTS(SELECT 1 FROM race_feed_posts
            WHERE id=:id AND race_id=:race AND hidden_at IS NULL)"""), {"id": post_id, "race": race_id}).scalar()
        if not visible:
            raise HTTPException(404, "Post not found")
        removed = db.execute(text("""DELETE FROM race_feed_reactions WHERE post_id=:id AND user_id=:actor
            RETURNING post_id"""), {"id": post_id, "actor": actor["id"]}).scalar_one_or_none()
        if removed is None:
            db.execute(text("INSERT INTO race_feed_reactions(post_id,user_id) VALUES (:id,:actor)"),
                       {"id": post_id, "actor": actor["id"]})
        count = db.execute(text("SELECT count(*) FROM race_feed_reactions WHERE post_id=:id"), {"id": post_id}).scalar_one()
    return {"post_id": post_id, "liked": removed is None, "like_count": count}


@router.put("/races/{race_id}/feed/{post_id}/photo")
async def put_post_photo(race_id: UUID, post_id: UUID, request: Request,
                         actor: dict = Depends(current_user), db: Session = Depends(get_db)):
    """The author adds one photo to their own post, re-encoded without location data."""
    from .race_map import PHOTO_MAX_UPLOAD_BYTES, PHOTO_TYPES, normalized_jpeg
    content_type = (request.headers.get("content-type") or "").split(";")[0].strip().lower()
    if content_type not in PHOTO_TYPES:
        raise HTTPException(415, "Upload a JPEG, PNG or WebP image")
    body = bytearray()
    async for chunk in request.stream():
        body.extend(chunk)
        if len(body) > PHOTO_MAX_UPLOAD_BYTES:
            raise HTTPException(413, "Photo is larger than 10 MB")
    if not body:
        raise HTTPException(422, "Photo is empty")
    race_viewer(db, actor, race_id)
    post = db.execute(text("""SELECT author_id,parent_id FROM race_feed_posts WHERE id=:id AND race_id=:race"""),
                      {"id": post_id, "race": race_id}).mappings().first()
    db.rollback()
    if post is None or post["author_id"] != actor["id"] or post["parent_id"] is not None:
        raise HTTPException(404, "Post not found")
    consume("feed_photo_account", actor["id"], 10)
    data, width, height = normalized_jpeg(bytes(body), PHOTO_TYPES[content_type])
    with db.begin():
        db.execute(text("""INSERT INTO race_feed_photos(post_id,data,width,height) VALUES (:id,:data,:w,:h)
            ON CONFLICT(post_id) DO UPDATE SET data=excluded.data,width=excluded.width,height=excluded.height"""),
            {"id": post_id, "data": data, "w": width, "h": height})
    return {"post_id": post_id, "has_photo": True}


@router.get("/races/{race_id}/feed/{post_id}/photo")
def get_post_photo(race_id: UUID, post_id: UUID, actor: dict = Depends(current_user), db: Session = Depends(get_db)):
    admin = race_viewer(db, actor, race_id)
    data = db.execute(text("""SELECT ph.data FROM race_feed_photos ph JOIN race_feed_posts f ON f.id=ph.post_id
        WHERE ph.post_id=:id AND f.race_id=:race AND (:admin OR f.hidden_at IS NULL)"""),
        {"id": post_id, "race": race_id, "admin": admin}).scalar_one_or_none()
    if data is None:
        raise HTTPException(404, "No photo")
    return Response(bytes(data), media_type="image/jpeg",
                    headers={"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"})


@router.post("/races/{race_id}/feed/{post_id}/hide")
def hide_comment(race_id: UUID, post_id: UUID, payload: Hide, actor: dict = Depends(current_user),
                 db: Session = Depends(get_db)):
    if actor["role_code"] not in ADMIN_ROLES:
        raise HTTPException(403, "Club administrators moderate the race feed")
    with db.begin():
        check_race_admin(db, actor, race_id)
        hidden = db.execute(text("""UPDATE race_feed_posts SET hidden_at=now(),hidden_by=:actor,hidden_reason=:reason
            WHERE id=:id AND race_id=:race AND kind='comment' AND hidden_at IS NULL RETURNING id"""),
            {"actor": actor["id"], "reason": payload.reason.strip(), "id": post_id, "race": race_id}).scalar_one_or_none()
        if hidden is None:
            raise HTTPException(404, "Comment not found")
        db.execute(text("""INSERT INTO audit_logs(actor_id,action,entity_type,entity_id)
            VALUES (:actor,'race_feed.comment_hidden','race_feed_post',:id)"""), {"actor": actor["id"], "id": post_id})
    return {"id": post_id, "hidden": True}


# ---------------------------------------------------------------- direct messages

def share_club(db: Session, a, b) -> bool:
    return bool(db.execute(text("""SELECT EXISTS(SELECT 1 FROM club_memberships x JOIN club_memberships y
        ON y.club_id=x.club_id JOIN users u ON u.id=y.user_id
        WHERE x.user_id=:a AND y.user_id=:b AND u.status='active')"""), {"a": a, "b": b}).scalar())


@router.get("/messages/contacts")
def contacts(actor: dict = Depends(current_user), db: Session = Depends(get_db)):
    rows = db.execute(text("""
        SELECT u.id,u.full_name,
               (SELECT string_agg(DISTINCT m2.club_role, ',') FROM club_memberships m2
                 JOIN club_memberships mine ON mine.club_id=m2.club_id AND mine.user_id=:actor
                 WHERE m2.user_id=u.id) AS club_roles,
               (SELECT count(*) FROM direct_messages d WHERE d.sender_id=u.id AND d.recipient_id=:actor
                 AND d.read_at IS NULL) AS unread,
               (SELECT max(d.created_at) FROM direct_messages d WHERE (d.sender_id=u.id AND d.recipient_id=:actor)
                 OR (d.sender_id=:actor AND d.recipient_id=u.id)) AS last_message_at
        FROM users u
        WHERE u.id<>:actor AND u.status='active' AND EXISTS(SELECT 1 FROM club_memberships a
            JOIN club_memberships b ON b.club_id=a.club_id WHERE a.user_id=:actor AND b.user_id=u.id)
        ORDER BY last_message_at DESC NULLS LAST,u.full_name LIMIT 500
    """), {"actor": actor["id"]}).mappings().all()
    return [{**dict(r), "role": "admin" if "admin" in (r["club_roles"] or "") else (r["club_roles"] or "member").split(",")[0]}
            for r in rows]


@router.get("/messages/unread")
def unread(actor: dict = Depends(current_user), db: Session = Depends(get_db)):
    count = db.execute(text("SELECT count(*) FROM direct_messages WHERE recipient_id=:actor AND read_at IS NULL"),
                       {"actor": actor["id"]}).scalar_one()
    return {"unread": count}


@router.get("/messages/with/{user_id}")
def conversation(user_id: UUID, actor: dict = Depends(current_user), db: Session = Depends(get_db)):
    if user_id == actor["id"] or not share_club(db, actor["id"], user_id):
        raise HTTPException(404, "Contact not found")
    db.rollback()
    with db.begin():
        db.execute(text("""UPDATE direct_messages SET read_at=now()
            WHERE sender_id=:other AND recipient_id=:actor AND read_at IS NULL"""), {"other": user_id, "actor": actor["id"]})
        rows = db.execute(text("""
            SELECT * FROM (SELECT id,sender_id,body,created_at,read_at FROM direct_messages
              WHERE (sender_id=:actor AND recipient_id=:other) OR (sender_id=:other AND recipient_id=:actor)
              ORDER BY created_at DESC,id DESC LIMIT :limit) latest ORDER BY created_at,id
        """), {"actor": actor["id"], "other": user_id, "limit": CONVERSATION_LIMIT}).mappings().all()
        name = db.execute(text("SELECT full_name FROM users WHERE id=:id"), {"id": user_id}).scalar_one()
    return {"contact": {"id": user_id, "full_name": name}, "messages": [{
        "id": r["id"], "mine": r["sender_id"] == actor["id"], "body": r["body"],
        "created_at": r["created_at"], "read": r["read_at"] is not None} for r in rows]}


@router.post("/messages/with/{user_id}", status_code=201)
def send(user_id: UUID, payload: Message, actor: dict = Depends(current_user), db: Session = Depends(get_db)):
    body = payload.body.strip()
    if not body:
        raise HTTPException(422, "Write something first")
    if user_id == actor["id"] or not share_club(db, actor["id"], user_id):
        raise HTTPException(404, "Contact not found")
    db.rollback()
    consume("message_send_account", actor["id"], 20)
    with db.begin():
        message_id = db.execute(text("""INSERT INTO direct_messages(sender_id,recipient_id,body)
            VALUES (:actor,:other,:body) RETURNING id"""), {"actor": actor["id"], "other": user_id, "body": body}).scalar_one()
    return {"id": message_id}
