from __future__ import annotations

import hashlib
import json
import secrets
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import (
    DELIVERY_CLAIMED,
    DELIVERY_COMPLETED,
    DELIVERY_EXECUTING,
    DELIVERY_FAILED,
    DELIVERY_PENDING,
    OUTCOMES,
    Delivery,
    DeliveryAttempt,
    new_id,
    utcnow,
)


class DeliveryError(RuntimeError):
    def __init__(self, code: str, status_code: int = 400) -> None:
        self.code = code
        self.status_code = status_code
        super().__init__(code)


def canonical_sha256(payload: dict) -> str:
    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def enqueue(
    session: Session,
    client_uid: str,
    action: dict,
    idempotency_key: str = "",
) -> Delivery:
    key = idempotency_key.strip() or new_id("idem")
    existing = session.scalar(select(Delivery).where(Delivery.idempotency_key == key))
    if existing is not None:
        return existing
    delivery = Delivery(
        delivery_id=new_id("dlv"),
        client_uid=client_uid,
        action_type=str(action.get("type") or "send_text"),
        payload_json=json.dumps(action, ensure_ascii=False),
        payload_sha256=canonical_sha256(action),
        idempotency_key=key,
        status=DELIVERY_PENDING,
    )
    session.add(delivery)
    session.flush()
    return delivery


def _expired(delivery: Delivery, now: datetime) -> bool:
    return bool(delivery.lease_expires_at and delivery.lease_expires_at < now)


def claim(
    session: Session,
    client_uid: str,
    owner_token: str,
    lease_seconds: int,
    supported_action_types: list[str] | None = None,
) -> Delivery | None:
    now = utcnow()
    rows = session.scalars(
        select(Delivery)
        .where(Delivery.client_uid == client_uid)
        .where(Delivery.status.in_((DELIVERY_PENDING, DELIVERY_CLAIMED, DELIVERY_EXECUTING)))
        .order_by(Delivery.created_at.asc())
    ).all()
    supported = set(supported_action_types or [])
    for delivery in rows:
        if delivery.status == DELIVERY_PENDING:
            pass
        elif not _expired(delivery, now):
            continue
        if supported and delivery.action_type not in supported:
            continue
        delivery.status = DELIVERY_CLAIMED
        delivery.owner_token = owner_token
        delivery.lease_expires_at = now + timedelta(seconds=lease_seconds)
        delivery.attempt_id = int(delivery.attempt_id or 0) + 1
        session.add(
            DeliveryAttempt(
                delivery_id=delivery.delivery_id,
                attempt_id=delivery.attempt_id,
                started_at=now,
            )
        )
        session.flush()
        return delivery
    return None


def _load_owned(session: Session, delivery_id: str, owner_token: str) -> Delivery:
    delivery = session.get(Delivery, delivery_id)
    if delivery is None:
        raise DeliveryError("delivery_not_found", 404)
    if delivery.owner_token and delivery.owner_token != owner_token:
        raise DeliveryError("delivery_owner_mismatch", 409)
    return delivery


def start(
    session: Session,
    delivery_id: str,
    owner_token: str,
    payload_sha256: str,
    lease_seconds: int,
) -> Delivery:
    delivery = _load_owned(session, delivery_id, owner_token)
    if delivery.status not in (DELIVERY_CLAIMED, DELIVERY_EXECUTING):
        raise DeliveryError(f"invalid_state_{delivery.status}", 409)
    if payload_sha256 and payload_sha256 != delivery.payload_sha256:
        raise DeliveryError("payload_sha256_mismatch", 409)
    delivery.status = DELIVERY_EXECUTING
    delivery.lease_expires_at = utcnow() + timedelta(seconds=lease_seconds)
    session.flush()
    return delivery


def heartbeat(
    session: Session, delivery_id: str, owner_token: str, attempt_id: int, lease_seconds: int
) -> Delivery:
    delivery = _load_owned(session, delivery_id, owner_token)
    if attempt_id and int(attempt_id) != int(delivery.attempt_id):
        raise DeliveryError("attempt_mismatch", 409)
    if delivery.status not in (DELIVERY_CLAIMED, DELIVERY_EXECUTING):
        raise DeliveryError(f"invalid_state_{delivery.status}", 409)
    delivery.lease_expires_at = utcnow() + timedelta(seconds=lease_seconds)
    session.flush()
    return delivery


def ack(
    session: Session,
    delivery_id: str,
    owner_token: str,
    attempt_id: int,
    outcome: str,
    provider_reference: str = "",
    error_code: str = "",
    error_message: str = "",
) -> Delivery:
    delivery = _load_owned(session, delivery_id, owner_token)
    if outcome not in OUTCOMES:
        raise DeliveryError("invalid_outcome", 400)
    if attempt_id and int(attempt_id) != int(delivery.attempt_id):
        raise DeliveryError("attempt_mismatch", 409)
    if delivery.status in (DELIVERY_COMPLETED, DELIVERY_FAILED):
        return delivery
    delivery.outcome = outcome
    delivery.provider_reference = provider_reference[:160]
    delivery.error_code = error_code[:80]
    delivery.error_message = error_message[:2000]
    delivery.completed_at = utcnow()
    delivery.lease_expires_at = None
    if outcome == "retryable_before_write":
        delivery.status = DELIVERY_PENDING
        delivery.owner_token = ""
    elif outcome == "uncertain":
        delivery.status = DELIVERY_FAILED
    elif outcome == "not_performed":
        delivery.status = DELIVERY_FAILED
    else:
        delivery.status = DELIVERY_COMPLETED
    for attempt in delivery.attempts:
        if attempt.attempt_id == delivery.attempt_id:
            attempt.ended_at = utcnow()
            attempt.outcome = outcome
    session.flush()
    return delivery


def serialize(delivery: Delivery, include_payload: bool = False) -> dict:
    data = {
        "delivery_id": delivery.delivery_id,
        "client_uid": delivery.client_uid,
        "action_type": delivery.action_type,
        "status": delivery.status,
        "outcome": delivery.outcome,
        "attempt_id": delivery.attempt_id,
        "idempotency_key": delivery.idempotency_key,
        "payload_sha256": delivery.payload_sha256,
        "provider_reference": delivery.provider_reference,
        "error_code": delivery.error_code,
        "error_message": delivery.error_message,
        "created_at": delivery.created_at.isoformat() + "Z",
        "updated_at": delivery.updated_at.isoformat() + "Z",
        "completed_at": delivery.completed_at.isoformat() + "Z" if delivery.completed_at else None,
    }
    if include_payload:
        data["payload"] = json.loads(delivery.payload_json or "{}")
    return data


def new_owner_token() -> str:
    return secrets.token_urlsafe(18)