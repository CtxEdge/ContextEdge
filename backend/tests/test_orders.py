from sqlalchemy import func, select

from app.core.identity import find_party_by_phone
from app.models import Customer, Interaction, InteractionItem, Party, QuarantineEntry


def test_aggregator_phone_goes_to_quarantine(client, db):
    r = client.post("/sim/orders", json={"outlet_code": "KORAMANGALA", "order_from": "ZOMATO",
                                         "order_type": "Delivery", "phone": "9876500003"})
    assert r.json()["channel"] == "ZOMATO" and not r.json()["linked_to_guest"]
    assert db.scalar(select(func.count()).select_from(QuarantineEntry)) == 1
    assert db.scalar(select(func.count()).select_from(Party)) == 0


def test_pos_order_links_only_to_known_guest(client, db):
    r = client.post("/sim/orders", json={"outlet_code": "ADYAR", "phone": "9876500004"})
    assert not r.json()["linked_to_guest"]  # a bill alone never creates a profile
    assert db.scalar(select(func.count()).select_from(Party)) == 0

    client.post("/sim/whatsapp", json={"phone": "919876500004", "text": "KTH-ADYAR-BILL"})
    r = client.post("/sim/orders", json={"outlet_code": "ADYAR", "phone": "98765 00004"})
    assert r.json()["linked_to_guest"] and r.json()["channel"] == "DINE_IN"
    cust = db.scalar(select(Customer).where(Customer.code == "KTH"))
    party = find_party_by_phone(db, cust.customer_id, "919876500004")
    assert db.scalar(select(func.count()).select_from(Interaction).where(Interaction.party_id == party.party_id)) == 1
    assert db.scalar(select(func.count()).select_from(InteractionItem)) >= 2


def test_batch_and_unknown_outlet(client):
    assert client.post("/sim/orders/batch?n=30").json()["ingested"] == 30
    assert client.post("/sim/orders", json={"outlet_code": "NOWHERE"}).status_code == 400
