import pytest
from sqlalchemy import select

from app.core import consent
from app.core.identity import get_or_create_party_by_phone
from app.models import Customer
from app.whatsapp import outbound
from app.whatsapp.sender import text


def _guest(db):
    cust = db.scalar(select(Customer).where(Customer.code == "KTH"))
    party, _ = get_or_create_party_by_phone(db, cust.customer_id, "919876500002", "STAFF_ENTRY")
    return cust, party


def test_marketing_blocked_without_consent(db, sender):
    cust, party = _guest(db)
    with pytest.raises(outbound.GateBlocked):
        outbound.send(db, customer_id=cust.customer_id, party_id=party.party_id, purpose="MARKETING",
                      payload=text("Festival pre-orders open"))
    assert sender.sent == []


def test_transactional_consent_does_not_cover_marketing(db, sender):
    cust, party = _guest(db)
    consent.grant(db, customer_id=cust.customer_id, party_id=party.party_id, purpose="TRANSACTIONAL",
                  capture_source="POS_COUNTER", actor="staff")
    with pytest.raises(outbound.GateBlocked):
        outbound.send(db, customer_id=cust.customer_id, party_id=party.party_id, purpose="MARKETING",
                      payload=text("offer"))


def test_frequency_cap(db, sender):
    cust, party = _guest(db)
    consent.grant(db, customer_id=cust.customer_id, party_id=party.party_id, purpose="MARKETING",
                  capture_source="POS_COUNTER", actor="staff")
    for _ in range(2):
        outbound.send(db, customer_id=cust.customer_id, party_id=party.party_id, purpose="MARKETING", payload=text("x"))
    with pytest.raises(outbound.GateBlocked, match="frequency cap"):
        outbound.send(db, customer_id=cust.customer_id, party_id=party.party_id, purpose="MARKETING", payload=text("x"))
    assert len(sender.sent) == 2


def test_service_reply_needs_recent_inbound(db, sender):
    cust, party = _guest(db)
    with pytest.raises(outbound.GateBlocked, match="service window"):
        outbound.send(db, customer_id=cust.customer_id, party_id=party.party_id, purpose="SERVICE_REPLY",
                      payload=text("hello"))
