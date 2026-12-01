"""Race feed and direct messages.

Race feed: comments from the race club's admins, members and guests, plus
automatic notices (registration opened, race started, schedule changed, clocking
closed, winner). Club administrators can hide a comment, with a reason; hidden
comments disappear for everyone else.

Direct messages: private between two people who share a club. Administrators do
not see other people's messages. Nothing here affects timing or results.
"""
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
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
    body: str = Field(min_length=1, max_length=1000)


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


@router.get("/races/{race_id}/feed")
def race_feed(race_id: UUID, actor: dict = Depends(current_user), db: Session = Depends(get_db)):
    admin = race_viewer(db, actor, race_id)
    db.rollback()
    close_expired_races(race_id)
    add_finish_notices(db, race_id)
    rows = db.execute(text("""
        SELECT * FROM (
          SELECT f.id,f.kind,f.topic,f.body,f.created_at,f.hidden_at,f.hidden_reason,f.author_id,
                 u.full_name AS author_name,u.role_code AS author_role
          FROM race_feed_posts f LEFT JOIN users u ON u.id=f.author_id
          WHERE f.race_id=:race AND (:admin OR f.hidden_at IS NULL)
          ORDER BY f.created_at DESC,f.id DESC LIMIT :limit) latest
        ORDER BY created_at,id
    """), {"race": race_id, "admin": admin, "limit": FEED_LIMIT}).mappings().all()
    return {"race_id": race_id, "can_moderate": admin, "posts": [{
        "id": r["id"], "kind": r["kind"], "topic": r["topic"], "body": r["body"], "created_at": r["created_at"],
        "author_name": r["author_name"] if r["kind"] == "comment" else None,
        "author_role": r["author_role"] if r["kind"] == "comment" else None,
        "mine": r["author_id"] == actor["id"], "hidden": r["hidden_at"] is not None,
        **({"hidden_reason": r["hidden_reason"]} if admin else {}),
    } for r in rows]}


@router.post("/races/{race_id}/feed", status_code=201)
def post_comment(race_id: UUID, payload: Post, actor: dict = Depends(current_user), db: Session = Depends(get_db)):
    body = payload.body.strip()
    if not body:
        raise HTTPException(422, "Write something first")
    race_viewer(db, actor, race_id)
    db.rollback()
    consume("feed_post_account", actor["id"], 10)
    with db.begin():
        post_id = db.execute(text("""INSERT INTO race_feed_posts(race_id,author_id,kind,body)
            VALUES (:race,:actor,'comment',:body) RETURNING id"""),
            {"race": race_id, "actor": actor["id"], "body": body}).scalar_one()
    return {"id": post_id}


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
