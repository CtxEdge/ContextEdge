"""Order ingest from a Petpooja-style order webhook (TDD §5B), plus a simulator.

ASSUMED PAYLOAD SHAPE: Petpooja has no public API docs; this shape is our guess for the
prototype and sits behind `map_order()`, so the real payload only changes this file once
partner access is granted.

Identity rule (FR-1.1, FR-1.2): a phone becomes an identity key only if the guest gave it to the
brand directly (dine-in / takeaway at the counter). Aggregator relay numbers (Zomato, Swiggy)
go to the quarantine pool and are never linked to a guest or messaged.
"""

import random
import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.identity import InvalidPhone, find_party_by_phone, normalize_phone, phone_hash
from app.models import Channel, Customer, Interaction, InteractionItem, Item, Location, QuarantineEntry, RawEvent

ORDER_FROM_TO_CHANNEL = {"POS": None, "ZOMATO": "ZOMATO", "SWIGGY": "SWIGGY", "MAGICPIN": "MAGICPIN", "WEB": "BRAND_WEB"}
ORDER_TYPE_TO_CHANNEL = {"DINE IN": "DINE_IN", "PICK UP": "TAKEAWAY", "DELIVERY": "BRAND_WEB"}


def map_order(payload: dict) -> dict:
    o = payload["order"]
    order_from = (o.get("order_from") or "POS").upper()
    channel = ORDER_FROM_TO_CHANNEL.get(order_from) or ORDER_TYPE_TO_CHANNEL.get((o.get("order_type") or "").upper(), "DINE_IN")
    return {
        "outlet_code": payload["restaurant"]["code"],
        "order_id": str(o["orderID"]),
        "channel_id": channel,
        "occurred_at": datetime.fromisoformat(o["created_on"]),
        "total": Decimal(str(o.get("total", 0))),
        "phone": (payload.get("customer") or {}).get("phone"),
        "guest_name": (payload.get("customer") or {}).get("name"),
        "table": o.get("table_no"),
        "items": [{"code": i["itemid"], "name": i["name"], "qty": int(i.get("quantity", 1)),
                   "amount": Decimal(str(i.get("total", 0)))} for i in payload.get("items", [])],
    }


def ingest(db: Session, customer: Customer, payload: dict) -> Interaction | None:
    raw = RawEvent(customer_id=customer.customer_id, source="petpooja", payload=payload)
    db.add(raw)
    db.flush()
    o = map_order(payload)
    existing = db.scalar(select(Interaction).where(Interaction.customer_id == customer.customer_id,
                                                   Interaction.source_ref == o["order_id"]))
    if existing:
        raw.processed = True
        return existing
    outlet = db.scalar(select(Location).where(Location.customer_id == customer.customer_id,
                                              Location.code == o["outlet_code"]))
    if outlet is None:
        raw.error = f"unknown outlet {o['outlet_code']}"
        return None
    channel = db.get(Channel, o["channel_id"])
    party = None
    if o["phone"]:
        try:
            phone = normalize_phone(o["phone"])
        except InvalidPhone:
            phone = None
        if phone and channel.kind == "INTERMEDIARY":
            db.add(QuarantineEntry(customer_id=customer.customer_id, channel_id=channel.channel_id,
                                   key_hash=phone_hash(phone), reference=o["order_id"],
                                   expires_at=o["occurred_at"] + timedelta(days=1)))
        elif phone:
            # Link only to a guest who already gave us this number (no new profile from a bill alone;
            # the number is captured with consent at the counter or via WhatsApp opt-in).
            party = find_party_by_phone(db, customer.customer_id, phone)
    inter = Interaction(customer_id=customer.customer_id, party_id=party.party_id if party else None,
                        location_id=outlet.location_id, channel_id=channel.channel_id, source_ref=o["order_id"],
                        occurred_at=o["occurred_at"], net_value=o["total"],
                        ext={"table": o["table"], "commission_pct": float(channel.commission_pct)})
    db.add(inter)
    db.flush()
    items = {i.code: i for i in db.scalars(select(Item).where(Item.customer_id == customer.customer_id))}
    for line in o["items"]:
        item = items.get(line["code"])
        db.add(InteractionItem(interaction_id=inter.interaction_id, item_id=item.item_id if item else None,
                               name=line["name"], quantity=line["qty"], amount=line["amount"]))
    raw.processed = True
    db.flush()
    return inter


def simulate_order(outlet_code: str, menu: list[dict], *, order_from: str = "POS", order_type: str = "Dine In",
                   phone: str | None = None, name: str | None = None, when: datetime | None = None,
                   rng: random.Random | None = None) -> dict:
    """Build one order payload in the assumed Petpooja shape."""
    rng = rng or random.Random()
    picks = rng.sample(menu, k=min(len(menu), rng.randint(1, 4)))
    items = []
    for m in picks:
        q = rng.randint(1, 2)
        items.append({"itemid": m["code"], "name": m["name"], "quantity": q, "total": float(m["price"]) * q})
    when = when or datetime.now(timezone.utc)
    return {
        "restaurant": {"code": outlet_code},
        "order": {"orderID": f"PP-{uuid.uuid4().hex[:10].upper()}", "order_from": order_from, "order_type": order_type,
                  "created_on": when.isoformat(), "table_no": rng.randint(1, 20) if order_type == "Dine In" else None,
                  "total": round(sum(i["total"] for i in items), 2)},
        "customer": {"phone": phone, "name": name} if phone else {},
        "items": items,
    }
