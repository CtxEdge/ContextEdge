from sqlalchemy import select

from app.core.identity import find_party_by_phone
from app.models import ConsentRecord, Customer, PartyNote

PHONE = "919876500001"


def _customer(db):
    return db.scalar(select(Customer).where(Customer.code == "KTH"))


def _consents(db, party_id):
    return {c.purpose for c in db.scalars(select(ConsentRecord).where(
        ConsentRecord.party_id == party_id, ConsentRecord.is_active.is_(True)))}


def test_bag_qr_optin_with_marketing_and_note(client, sender, db):
    r = client.post("/sim/whatsapp", json={"phone": PHONE, "text": "Hi Kaveri! My code: KTH-ADYAR-BAG", "name": "Asha"})
    assert r.status_code == 200
    party = find_party_by_phone(db, _customer(db).customer_id, PHONE)
    assert party and party.display_name == "Asha"
    assert _consents(db, party.party_id) == {"TRANSACTIONAL", "FEEDBACK"}
    assert sender.sent[-1]["type"] == "interactive"
    assert "Adyar" in sender.sent[-1]["interactive"]["body"]["text"]

    client.post("/sim/whatsapp", json={"phone": PHONE, "button_id": "MKT_YES"})
    db.expire_all()
    assert "MARKETING" in _consents(db, party.party_id)
    mkt = db.scalar(select(ConsentRecord).where(ConsentRecord.party_id == party.party_id,
                                                ConsentRecord.purpose == "MARKETING"))
    assert mkt.capture_source == "BAG_QR"

    client.post("/sim/whatsapp", json={"phone": PHONE, "text": "Jain, no onion-garlic"})
    notes = db.scalars(select(PartyNote).where(PartyNote.party_id == party.party_id)).all()
    assert [n.text for n in notes] == ["Jain, no onion-garlic"] and not notes[0].is_sensitive


def test_marketing_declined_is_not_recorded(client, db):
    client.post("/sim/whatsapp", json={"phone": PHONE, "text": "KTH-TNAGAR-BILL"})
    client.post("/sim/whatsapp", json={"phone": PHONE, "button_id": "MKT_NO"})
    party = find_party_by_phone(db, _customer(db).customer_id, PHONE)
    assert "MARKETING" not in _consents(db, party.party_id)


def test_allergy_note_needs_health_consent(client, sender, db):
    client.post("/sim/whatsapp", json={"phone": PHONE, "text": "KTH-ADYAR-TABLE"})
    client.post("/sim/whatsapp", json={"phone": PHONE, "button_id": "MKT_NO"})
    client.post("/sim/whatsapp", json={"phone": PHONE, "text": "Peanut allergy"})
    assert "health or allergy" in sender.sent[-1]["interactive"]["body"]["text"]
    party = find_party_by_phone(db, _customer(db).customer_id, PHONE)
    assert db.scalars(select(PartyNote).where(PartyNote.party_id == party.party_id)).all() == []

    client.post("/sim/whatsapp", json={"phone": PHONE, "button_id": "HEALTH_YES"})
    db.expire_all()
    note = db.scalar(select(PartyNote).where(PartyNote.party_id == party.party_id))
    assert note.is_sensitive and note.consent_id is not None
    assert "HEALTH_NOTES" in _consents(db, party.party_id)


def test_allergy_note_discarded_without_consent(client, db):
    client.post("/sim/whatsapp", json={"phone": PHONE, "text": "KTH-ADYAR-TABLE"})
    client.post("/sim/whatsapp", json={"phone": PHONE, "button_id": "MKT_NO"})
    client.post("/sim/whatsapp", json={"phone": PHONE, "text": "Diabetic, less sugar"})
    client.post("/sim/whatsapp", json={"phone": PHONE, "button_id": "HEALTH_NO"})
    party = find_party_by_phone(db, _customer(db).customer_id, PHONE)
    assert db.scalars(select(PartyNote).where(PartyNote.party_id == party.party_id)).all() == []


def test_stop_revokes_everything(client, sender, db):
    client.post("/sim/whatsapp", json={"phone": PHONE, "text": "KTH-ADYAR-BAG"})
    client.post("/sim/whatsapp", json={"phone": PHONE, "button_id": "MKT_YES"})
    client.post("/sim/whatsapp", json={"phone": PHONE, "text": "stop"})
    party = find_party_by_phone(db, _customer(db).customer_id, PHONE)
    assert _consents(db, party.party_id) == set()
    assert "unsubscribed" in sender.sent[-1]["text"]["body"]


def test_free_text_goes_to_staff_not_ai(client, sender):
    client.post("/sim/whatsapp", json={"phone": PHONE, "text": "Is the Adyar branch open on Sunday?"})
    assert "team will get back to you" in sender.sent[-1]["text"]["body"]
