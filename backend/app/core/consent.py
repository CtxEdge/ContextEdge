"""Purpose-specific consent ledger and the consent gate (PR-2, FR-1.3, TDD §6C node_check_consent)."""

from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.audit import audit
from app.models import ConsentRecord

PURPOSES = {"TRANSACTIONAL", "MARKETING", "HEALTH_NOTES", "FEEDBACK", "ZOMATO_SHARED"}
CAPTURE_SOURCES = {"POS_COUNTER", "BOOKING", "TABLE_QR", "BAG_QR", "BILL_QR", "WHATSAPP", "ZOMATO", "MAGICPIN_ONDC"}

SCOPE_TEXT = {
    "TRANSACTIONAL": "Messages about your current order or visit (status, bill, service follow-up).",
    "FEEDBACK": "One short feedback request after a visit or order.",
    "MARKETING": "Offers, new menu items and festival pre-orders. Reply STOP any time.",
    "HEALTH_NOTES": "Storing your allergy or dietary notes so staff can serve you safely.",
}


class ConsentError(Exception):
    pass


def active_consent(db: Session, party_id, purpose: str, channel: str = "WHATSAPP") -> ConsentRecord | None:
    return db.scalar(
        select(ConsentRecord)
        .where(
            ConsentRecord.party_id == party_id,
            ConsentRecord.purpose == purpose,
            ConsentRecord.channel == channel,
            ConsentRecord.is_active.is_(True),
        )
        .order_by(ConsentRecord.granted_at.desc())
    )


def grant(
    db: Session, *, customer_id, party_id, purpose: str, capture_source: str, channel: str = "WHATSAPP",
    location_id=None, actor: str = "guest",
) -> ConsentRecord:
    if purpose not in PURPOSES:
        raise ConsentError(f"unknown purpose {purpose}")
    if capture_source not in CAPTURE_SOURCES:
        raise ConsentError(f"unknown capture source {capture_source}")
    existing = active_consent(db, party_id, purpose, channel)
    if existing:
        return existing
    rec = ConsentRecord(
        customer_id=customer_id, party_id=party_id, channel=channel, purpose=purpose,
        capture_source=capture_source, location_id=location_id,
        scope_text=SCOPE_TEXT.get(purpose, purpose), is_active=True,
    )
    db.add(rec)
    db.flush()
    audit(db, customer_id, actor, "consent.grant", "consent", rec.consent_id, {"purpose": purpose, "source": capture_source})
    return rec


def revoke(db: Session, *, customer_id, party_id, purpose: str | None = None, channel: str = "WHATSAPP", actor: str = "guest") -> int:
    """Revoke one purpose, or every purpose when purpose is None (a STOP)."""
    q = select(ConsentRecord).where(
        ConsentRecord.party_id == party_id, ConsentRecord.channel == channel, ConsentRecord.is_active.is_(True)
    )
    if purpose:
        q = q.where(ConsentRecord.purpose == purpose)
    n = 0
    for rec in db.scalars(q):
        rec.is_active = False
        rec.revoked_at = datetime.now(timezone.utc)
        n += 1
        audit(db, customer_id, actor, "consent.revoke", "consent", rec.consent_id, {"purpose": rec.purpose})
    return n


def require(db: Session, party_id, purpose: str, channel: str = "WHATSAPP") -> ConsentRecord:
    """The consent gate: hard-fails when no active consent covers this purpose."""
    rec = active_consent(db, party_id, purpose, channel)
    if rec is None:
        raise ConsentError(f"no active {purpose} consent on {channel}")
    return rec
