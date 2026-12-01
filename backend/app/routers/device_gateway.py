"""Hardware-independent, ESP32-compatible provisional ingestion gateway.

Uses a per-device opaque bearer token over TLS (hashed at rest), not an
attested clock. Arrival time is server receipt time. Offline buffered events
are accepted as evidence only, never automatically backdated or finalized.
"""
import hashlib
import hmac
import json
import secrets
from datetime import datetime
from uuid import UUID, uuid4
from typing import Literal
from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import text
from sqlalchemy.orm import Session
from ..auth import require_admin
from ..database import get_db, transaction_time
from ..race_schedule import require_open_clocking
from ..rate_limits import consume, device_ip
from ..club_access import check_loft_admin, check_entry_membership

router=APIRouter(prefix="/devices",tags=["device-gateway"])

def digest(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()

class GatewayArrival(BaseModel):
    message_id: UUID
    race_id: UUID
    ring_uid: str = Field(min_length=1,max_length=200)
    offline_buffered: bool = False
    device_recorded_at: datetime | None = None
    adapter_type: Literal['simulator','usb_hid','serial','network'] | None = None
    protocol: str | None = Field(default=None, min_length=1, max_length=120)
    capture_mode: Literal['automatic','operator','simulated'] | None = None
    original_scan: str | None = Field(default=None, min_length=1, max_length=1024)

    @field_validator('ring_uid')
    @classmethod
    def nonblank_ring_uid(cls, value):
        if not value.strip():
            raise ValueError('Ring UID must not be blank')
        return value.strip()

    @field_validator('protocol', 'original_scan')
    @classmethod
    def nonblank_optional_evidence(cls, value):
        if value is not None and not value.strip():
            raise ValueError('Provided reader evidence must not be blank')
        return value

    @field_validator('device_recorded_at')
    @classmethod
    def aware_timestamp(cls, value):
        if value is not None and (value.tzinfo is None or value.utcoffset() is None):
            raise ValueError('Reader timestamps must include a timezone')
        return value


def arrival_fingerprint(payload: GatewayArrival) -> str:
    """Stable replay fingerprint; preserve historical hashes for absent fields."""
    optional = {'adapter_type', 'protocol', 'capture_mode', 'original_scan'}
    envelope = payload.model_dump(mode='json', exclude=optional)
    for field in optional:
        if getattr(payload, field) is not None:
            envelope[field] = getattr(payload, field)
    return digest(json.dumps(envelope, sort_keys=True))


class ReaderCreate(BaseModel):
    loft_id: UUID
    device_identifier: str = Field(min_length=1, max_length=200)
    reader_adapter: Literal['simulator','usb_hid','serial','network']
    reader_protocol: str = Field(min_length=1, max_length=120)

    @field_validator('device_identifier','reader_protocol')
    @classmethod
    def nonblank(cls, value):
        if not value.strip():
            raise ValueError('Value must not be blank')
        return value.strip()


class ReaderHeartbeat(BaseModel):
    reader_state: Literal['not_probed', 'waiting', 'error'] = 'not_probed'
    pending_count: int = Field(ge=0, le=1000000000, strict=True)
    rejected_count: int = Field(ge=0, le=1000000000, strict=True)


def authenticated_device(db, device_id, token):
    if not token or len(token) > 256:
        raise HTTPException(401, 'Device token required')
    # Acquire the serialization lock before reading credentials. A joined read
    # can retain an old credential snapshot while waiting for the device lock.
    device = db.execute(text('''SELECT id,loft_id,status,reader_adapter,reader_protocol
        FROM devices WHERE id=:id FOR UPDATE'''), {'id': device_id}).mappings().first()
    credential = db.execute(text('''SELECT secret_hash,revoked_at
        FROM device_gateway_credentials WHERE device_id=:id'''), {'id': device_id}).mappings().first()
    if (not device or not credential or device['status'] != 'active' or credential['revoked_at'] is not None
            or not hmac.compare_digest(credential['secret_hash'], digest(token))):
        raise HTTPException(401, 'Device authentication failed')
    return device


@router.post('/{device_id}/heartbeat', dependencies=[Depends(device_ip)])
def heartbeat(device_id: UUID, payload: ReaderHeartbeat,
              x_device_token: str | None = Header(default=None), db: Session = Depends(get_db)):
    with db.begin():
        authenticated_device(db, device_id, x_device_token)
        consume('device_heartbeat_device', device_id, 6)
        received = db.execute(text('''UPDATE devices SET heartbeat_at=clock_timestamp(),
            reported_reader_state=:state,reported_pending_count=:pending,
            reported_rejected_count=:rejected WHERE id=:id RETURNING heartbeat_at'''),
            {'id': device_id, 'state': payload.reader_state, 'pending': payload.pending_count,
             'rejected': payload.rejected_count}).scalar_one()
    return {'device_id': device_id, 'received_at': received, 'official_result_created': False}


@router.post('/{device_id}/revoke')
def revoke_reader(device_id: UUID, actor: dict = Depends(require_admin), db: Session = Depends(get_db)):
    with db.begin():
        loft = db.execute(text('SELECT loft_id FROM devices WHERE id=:id'), {'id': device_id}).scalar_one_or_none()
        if loft is None:
            raise HTTPException(404, 'Device not found')
        check_loft_admin(db, actor, loft)
        db.execute(text('SELECT id FROM devices WHERE id=:id FOR UPDATE'), {'id': device_id})
        db.execute(text('DELETE FROM reader_enrollments WHERE device_id=:id'), {'id': device_id})
        db.execute(text('UPDATE device_gateway_credentials SET revoked_at=clock_timestamp() WHERE device_id=:id'), {'id': device_id})
        db.execute(text('''UPDATE devices SET heartbeat_at=NULL,reported_reader_state=NULL,
            reported_pending_count=NULL,reported_rejected_count=NULL WHERE id=:id'''), {'id': device_id})
        db.execute(text('''INSERT INTO audit_logs(actor_id,action,entity_type,entity_id)
            VALUES (:actor,'device.gateway_credentials_revoked','device',:id)'''), {'actor': actor['id'], 'id': device_id})
    return {'device_id': device_id, 'credential_status': 'revoked'}


@router.post('', status_code=201)
def register_reader(payload: ReaderCreate, actor: dict=Depends(require_admin),
                    db: Session=Depends(get_db)):
    from sqlalchemy.exc import IntegrityError
    device_id = uuid4()
    try:
        with db.begin():
            check_loft_admin(db, actor, payload.loft_id)
            db.execute(text('''INSERT INTO devices(id,loft_id,device_identifier,reader_adapter,reader_protocol)
                VALUES (:id,:loft_id,:device_identifier,:reader_adapter,:reader_protocol)'''),
                {'id': device_id, **payload.model_dump()})
            db.execute(text('''INSERT INTO audit_logs(actor_id,action,entity_type,entity_id)
                VALUES (:actor,'device.registered','device',:id)'''),
                {'actor': actor['id'], 'id': device_id})
    except IntegrityError as exc:
        raise HTTPException(409, 'Identifier already registered or loft already has an active reader') from exc
    return {'id': device_id, **payload.model_dump(), 'status': 'active'}


@router.get('')
def list_readers(actor: dict=Depends(require_admin), db: Session=Depends(get_db)):
    rows = db.execute(text('''SELECT d.id,d.loft_id,d.device_identifier,d.status,d.last_seen_at,
        d.reader_adapter,d.reader_protocol,d.heartbeat_at,d.reported_reader_state,
        d.reported_pending_count,d.reported_rejected_count,
        CASE WHEN invite.device_id IS NULL THEN 'none'
             WHEN invite.consumed_at IS NOT NULL THEN 'consumed'
             WHEN invite.expires_at<=clock_timestamp() THEN 'expired'
             ELSE 'pending' END AS enrollment_status,
        CASE WHEN g.device_id IS NULL THEN 'unprovisioned' WHEN g.revoked_at IS NOT NULL THEN 'revoked'
             ELSE 'provisioned' END AS credential_status,
        CASE WHEN d.status<>'active' THEN 'inactive'
             WHEN g.device_id IS NULL THEN 'unprovisioned' WHEN g.revoked_at IS NOT NULL THEN 'revoked'
             WHEN d.heartbeat_at IS NULL THEN 'never_seen'
             WHEN d.heartbeat_at < clock_timestamp()-interval '90 seconds' THEN 'stale'
             ELSE 'recent' END AS gateway_status
        FROM devices d JOIN lofts l ON l.id=d.loft_id
        LEFT JOIN device_gateway_credentials g ON g.device_id=d.id
        LEFT JOIN reader_enrollments invite ON invite.device_id=d.id
        WHERE EXISTS(SELECT 1 FROM club_memberships a JOIN club_memberships m ON m.club_id=a.club_id
            WHERE a.user_id=:actor AND a.club_role='admin' AND m.user_id=l.user_id
            AND m.club_role IN ('member','guest'))
        ORDER BY d.device_identifier LIMIT 1000'''), {'actor': actor['id']}).mappings().all()
    return [dict(row) for row in rows]

@router.post("/{device_id}/provision")
def provision(device_id: UUID, actor: dict=Depends(require_admin),
              db: Session=Depends(get_db)):
    secret=secrets.token_urlsafe(48)
    with db.begin():
        loft = db.execute(text("SELECT loft_id FROM devices WHERE id=:id"),
                          {"id": device_id}).scalar_one_or_none()
        if loft is None:
            raise HTTPException(404, "Active device not found")
        check_loft_admin(db, actor, loft)
        device=db.execute(text("SELECT id FROM devices WHERE id=:id AND status='active' FOR UPDATE"),
                          {"id":device_id}).scalar_one_or_none()
        if device is None:
            raise HTTPException(404,"Active device not found")
        db.execute(text('DELETE FROM reader_enrollments WHERE device_id=:id'), {'id': device_id})
        db.execute(text("""
            INSERT INTO device_gateway_credentials(device_id,secret_hash,provisioned_by)
            VALUES (:device,:hash,:actor)
            ON CONFLICT(device_id) DO UPDATE
            SET secret_hash=excluded.secret_hash,provisioned_by=excluded.provisioned_by,
                provisioned_at=now(),revoked_at=NULL
        """),{"device":device_id,"hash":digest(secret),"actor":actor["id"]})
        db.execute(text("""
            INSERT INTO audit_logs(actor_id,action,entity_type,entity_id)
            VALUES (:actor,'device.gateway_credentials_rotated','device',:device)
        """),{"actor":actor["id"],"device":device_id})
        db.execute(text('''UPDATE devices SET heartbeat_at=NULL,reported_reader_state=NULL,
            reported_pending_count=NULL,reported_rejected_count=NULL WHERE id=:id'''), {'id': device_id})
    return {"device_id":device_id,"device_token":secret,
            "warning":"Token displayed once. Store securely; HTTPS required. Prototype only."}

@router.post("/{device_id}/arrivals",status_code=202,dependencies=[Depends(device_ip)])
def receive_arrival(device_id: UUID,payload: GatewayArrival,
                    x_device_token: str | None=Header(default=None),
                    db: Session=Depends(get_db)):
    if not x_device_token or len(x_device_token)>256:
        raise HTTPException(401,"Device token required")
    event_id=uuid4()
    fingerprint = arrival_fingerprint(payload)
    with db.begin():
        # Match QR's race-before-reader lock order. Closing cannot overtake a
        # new arrival; exact replay recovery still precedes active-state checks.
        db.execute(text('SELECT id FROM races WHERE id=:id FOR SHARE'), {'id': payload.race_id})
        device=authenticated_device(db, device_id, x_device_token)
        consume('device_scan_device', device_id, 600)
        if device['reader_adapter'] != 'unspecified' and (
                payload.adapter_type != device['reader_adapter'] or payload.protocol != device['reader_protocol']):
            raise HTTPException(422, 'Reader adapter/protocol does not match registered configuration')
        if payload.capture_mode == 'simulated' and payload.adapter_type != 'simulator':
            raise HTTPException(422, 'Simulated capture requires the simulator adapter')
        if payload.adapter_type == 'simulator' and payload.capture_mode not in (None, 'simulated'):
            raise HTTPException(422, 'Simulator events cannot claim physical automatic capture')
        prior=db.execute(text("""
            SELECT payload_hash,event_id FROM device_gateway_messages
            WHERE device_id=:device AND message_id=:message
        """),{"device":device_id,"message":payload.message_id}).mappings().first()
        if prior:
            if prior["payload_hash"]!=fingerprint:
                raise HTTPException(409,"Message identifier reused with different content")
            prior_entry = db.execute(text("SELECT entry_id FROM clocking_events WHERE id=:id"),
                                     {"id": prior["event_id"]}).scalar_one()
            check_entry_membership(db, prior_entry)
            return {"event_id":prior["event_id"],"duplicate_request":True,
                    "status":"pending","official_result_created":False}
        race=db.execute(text("""
            SELECT status,actual_release_at,scheduled_end_at FROM races WHERE id=:id
        """),{"id":payload.race_id}).mappings().first()
        if not race or race["status"]!="active" or race["actual_release_at"] is None:
            raise HTTPException(409,"Race not active")
        entry=db.execute(text("""
            SELECT e.id FROM race_entries e
            JOIN rfid_rings ring ON ring.pigeon_id=e.pigeon_id AND ring.revoked_at IS NULL
            WHERE e.race_id=:race AND e.loft_id=:loft AND e.status='registered'
              AND e.expected_method='RFID' AND ring.uid=:ring
        """),{"race":payload.race_id,"loft":device["loft_id"],"ring":payload.ring_uid}).scalar_one_or_none()
        if entry is None:
            raise HTTPException(404,"Registered ring not found at device loft")
        check_entry_membership(db, entry)
        now=transaction_time(db)
        if now<=race["actual_release_at"]:
            raise HTTPException(409,"Race has not been released")
        require_open_clocking(race["scheduled_end_at"], now)
        metadata=json.dumps({"gateway":"universal-python" if payload.adapter_type else "esp32-prototype",
                             "adapter_type":payload.adapter_type,"protocol":payload.protocol,
                             "capture_mode":payload.capture_mode or 'unknown',
                             "original_scan":payload.original_scan,
                             "simulated":payload.adapter_type == 'simulator',
                             "offline_buffered":payload.offline_buffered,
                             "device_recorded_at":payload.device_recorded_at.isoformat() if payload.device_recorded_at else None,
                             "timestamp_trusted":False})
        db.execute(text("""
            INSERT INTO clocking_events(id,entry_id,method,device_id,idempotency_key,
                                        recorded_at,status,metadata)
            VALUES (:id,:entry,'RFID',:device,:key,:time,'pending',CAST(:meta AS jsonb))
        """),{"id":event_id,"entry":entry,"device":device_id,
              "key":f"gateway:{device_id}:{payload.message_id}","time":now,"meta":metadata})
        db.execute(text("""
            INSERT INTO device_gateway_messages(device_id,message_id,payload_hash,event_id)
            VALUES (:device,:message,:hash,:event)
        """),{"device":device_id,"message":payload.message_id,"hash":fingerprint,"event":event_id})
        db.execute(text("UPDATE devices SET last_seen_at=now() WHERE id=:device"),{"device":device_id})
    return {"event_id":event_id,"duplicate_request":False,
            "status":"pending","official_result_created":False,
            "timestamp_policy":"server_receipt; offline time untrusted"}
