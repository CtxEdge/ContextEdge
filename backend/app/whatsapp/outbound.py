"""Every outbound message passes the gates (TDD §5C): consent, service window, frequency cap; then it is logged."""

from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core import consent
from app.core.identity import phone_for_party
from app.models import Message
from app.whatsapp.sender import get_sender

SERVICE_WINDOW = timedelta(hours=24)  # WhatsApp customer-service window after the guest's last message
FREQUENCY_CAP = {"MARKETING": (2, timedelta(days=7)), "FEEDBACK": (1, timedelta(days=1))}


class GateBlocked(Exception):
    pass


def last_inbound_at(db: Session, party_id) -> datetime | None:
    return db.scalar(select(func.max(Message.created_at)).where(Message.party_id == party_id, Message.direction == "IN"))


def send(db: Session, *, customer_id, party_id, purpose: str, payload: dict, template_id: str | None = None,
         runtime: str = "core") -> Message:
    """purpose SERVICE_REPLY = a reply inside the 24h window to a message the guest sent us."""
    consent_rec = None
    now = datetime.now(timezone.utc)
    if purpose == "SERVICE_REPLY":
        last = last_inbound_at(db, party_id)
        if last is None or now - last > SERVICE_WINDOW:
            raise GateBlocked("outside the 24h service window; use an approved template with consent")
    else:
        try:
            consent_rec = consent.require(db, party_id, purpose)
        except consent.ConsentError as e:
            raise GateBlocked(str(e)) from e
        if purpose in FREQUENCY_CAP:
            limit, window = FREQUENCY_CAP[purpose]
            sent = db.scalar(select(func.count()).select_from(Message).where(
                Message.party_id == party_id, Message.direction == "OUT", Message.purpose == purpose,
                Message.created_at > now - window))
            if sent >= limit:
                raise GateBlocked(f"frequency cap reached for {purpose}")
    to = phone_for_party(db, party_id)
    if not to:
        raise GateBlocked("no consented phone for this guest")
    provider_id = get_sender().send(to, payload)
    msg = Message(customer_id=customer_id, party_id=party_id, direction="OUT", purpose=purpose,
                  template_id=template_id, consent_id=consent_rec.consent_id if consent_rec else None,
                  body=payload, provider_message_id=provider_id, status="SENT", runtime=runtime)
    db.add(msg)
    db.flush()
    return msg
