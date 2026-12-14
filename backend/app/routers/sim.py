"""Simulator endpoints for the demo: fake orders, fake guest WhatsApp messages, outbox view, QR links."""

import random
import urllib.parse

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import RedirectResponse
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import get_db
from app.hospitality import petpooja
from app.models import Customer, Location, Message
from app.routers.whatsapp import process
from app.seed import menu_rows
from app.whatsapp.inbound import build_button_webhook, build_text_webhook

router = APIRouter(tags=["simulator"])


def _customer(db: Session) -> Customer:
    c = db.scalar(select(Customer).where(Customer.code == get_settings().default_customer_code))
    if c is None:
        raise HTTPException(404, "run `python -m app.seed` first")
    return c


class OrderIn(BaseModel):
    outlet_code: str = "ADYAR"
    order_from: str = "POS"  # POS | ZOMATO | SWIGGY | WEB
    order_type: str = "Dine In"  # Dine In | Pick Up | Delivery
    phone: str | None = None
    name: str | None = None


@router.post("/sim/orders")
def sim_order(body: OrderIn, db: Session = Depends(get_db)):
    cust = _customer(db)
    payload = petpooja.simulate_order(body.outlet_code, menu_rows(), order_from=body.order_from,
                                      order_type=body.order_type, phone=body.phone, name=body.name)
    inter = petpooja.ingest(db, cust, payload)
    if inter is None:
        raise HTTPException(400, "order not ingested (unknown outlet?)")
    return {"order_id": inter.source_ref, "channel": inter.channel_id, "total": float(inter.net_value),
            "linked_to_guest": inter.party_id is not None}


@router.post("/sim/orders/batch")
def sim_batch(n: int = 50, seed: int = 7, db: Session = Depends(get_db)):
    cust = _customer(db)
    rng = random.Random(seed)
    outlets = [loc.code for loc in db.scalars(select(Location).where(Location.customer_id == cust.customer_id,
                                                                     Location.level == "location"))]
    count = 0
    for _ in range(min(n, 1000)):
        src = rng.choices(["POS", "ZOMATO", "SWIGGY"], weights=[6, 2, 2])[0]
        phone = f"9{rng.randint(100000000, 999999999)}" if rng.random() < 0.7 else None
        p = petpooja.simulate_order(rng.choice(outlets), menu_rows(), order_from=src,
                                    order_type="Delivery" if src != "POS" else "Dine In", phone=phone, rng=rng)
        if petpooja.ingest(db, cust, p):
            count += 1
    return {"ingested": count}


class GuestMessage(BaseModel):
    phone: str
    text: str | None = None
    button_id: str | None = None
    name: str = "Guest"


@router.post("/sim/whatsapp")
def sim_whatsapp(body: GuestMessage, db: Session = Depends(get_db)):
    """Pretend a guest sent us a WhatsApp message (same code path as the real webhook)."""
    payload = build_button_webhook(body.phone, body.button_id) if body.button_id else \
        build_text_webhook(body.phone, body.text or "", body.name)
    process(db, payload)
    return {"ok": True}


@router.get("/sim/outbox")
def outbox(limit: int = 20, db: Session = Depends(get_db)):
    rows = db.scalars(select(Message).order_by(Message.created_at.desc()).limit(min(limit, 200)))
    return [{"at": m.created_at.isoformat(), "dir": m.direction, "purpose": m.purpose, "body": m.body,
             "status": m.status} for m in rows]


@router.get("/qr/{outlet_code}/{kind}")
def qr_link(outlet_code: str, kind: str, db: Session = Depends(get_db)):
    """Target of the printed QR: opens WhatsApp with the outlet code prefilled."""
    kind = kind.upper()
    if kind not in ("BAG", "BILL", "TABLE"):
        raise HTTPException(404)
    cust = _customer(db)
    text = f"Hi {cust.name}! My code: {cust.code}-{outlet_code.upper()}-{kind}"
    return RedirectResponse(f"https://wa.me/{get_settings().wa_business_number}?text={urllib.parse.quote(text)}")
