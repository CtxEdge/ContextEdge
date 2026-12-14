"""Seed the simulated chain 'Kaveri Tiffin House' (fictional; matches the clickable prototype).

Idempotent: run `python -m app.seed` as often as you like.
"""

from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import session_factory
from app.models import Channel, Customer, Item, Location, StaffUser

CHANNELS = [
    ("DINE_IN", "DIRECT", 0, ""), ("TAKEAWAY", "DIRECT", 0, ""), ("WHATSAPP_DIRECT", "DIRECT", 0, ""),
    ("BRAND_WEB", "DIRECT", 0, ""), ("ZOMATO", "INTERMEDIARY", 25, "order_completion"),
    ("SWIGGY", "INTERMEDIARY", 25, "order_completion"), ("MAGICPIN", "INTERMEDIARY", 15, "order_completion"),
    ("ONDC", "INTERMEDIARY", 8, "order_completion"),
]

OUTLETS = [  # code, name, city, held_back (pilot control group)
    ("TNAGAR", "T. Nagar", "Chennai", False), ("ADYAR", "Adyar", "Chennai", False),
    ("ANNANAGAR", "Anna Nagar", "Chennai", False), ("VELACHERY", "Velachery", "Chennai", True),
    ("KORAMANGALA", "Koramangala", "Bengaluru", False), ("INDIRANAGAR", "Indiranagar", "Bengaluru", False),
    ("JAYANAGAR", "Jayanagar", "Bengaluru", True),
]

MENU = [
    ("IDLI", "Idli (2)", "Tiffin", 60), ("GHEE_PODI_IDLI", "Ghee Podi Idli", "Tiffin", 95),
    ("MASALA_DOSA", "Masala Dosa", "Dosa", 120), ("GHEE_ROAST", "Ghee Roast Dosa", "Dosa", 140),
    ("RAVA_DOSA", "Onion Rava Dosa", "Dosa", 130), ("POORI", "Poori Masala", "Tiffin", 110),
    ("PONGAL", "Ven Pongal", "Tiffin", 100), ("VADA", "Medu Vada (2)", "Tiffin", 70),
    ("MINI_MEALS", "Mini Meals", "Meals", 180), ("FILTER_COFFEE", "Filter Coffee", "Beverages", 45),
    ("BADAM_MILK", "Badam Milk", "Beverages", 70), ("KESARI", "Rava Kesari", "Sweets", 60),
]

STAFF = [
    ("Priya (captain)", "captain", "ADYAR", "captain.adyar"),
    ("Karthik (outlet manager)", "outlet_manager", "ADYAR", "manager.adyar"),
    ("Meena (owner)", "owner", None, "owner"),
    ("Data protection lead", "dpo", None, "dpo"),
]


def menu_rows() -> list[dict]:
    return [{"code": c, "name": n, "category": cat, "price": p} for c, n, cat, p in MENU]


def seed(db: Session) -> Customer:
    for cid, kind, pct, ret in CHANNELS:
        if not db.get(Channel, cid):
            db.add(Channel(channel_id=cid, kind=kind, commission_pct=Decimal(pct), retention_policy=ret))
    cust = db.scalar(select(Customer).where(Customer.code == "KTH"))
    if cust is None:
        cust = Customer(code="KTH", name="Kaveri Tiffin House", pack="hospitality.restaurant",
                        brand_voice={"tone": "warm, brief, South Indian hospitality", "languages": ["en", "ta"]},
                        ext={"simulated": True})
        db.add(cust)
        db.flush()
    brand = db.scalar(select(Location).where(Location.customer_id == cust.customer_id, Location.code == "BRAND"))
    if brand is None:
        brand = Location(customer_id=cust.customer_id, level="brand", code="BRAND", name=cust.name, ext={})
        db.add(brand)
        db.flush()
    locs = {}
    for code, name, city, held in OUTLETS:
        loc = db.scalar(select(Location).where(Location.customer_id == cust.customer_id, Location.code == code))
        if loc is None:
            loc = Location(customer_id=cust.customer_id, parent_id=brand.location_id, level="location", code=code,
                           name=f"{cust.name}, {name}", ext={"city": city, "held_back": held})
            db.add(loc)
            db.flush()
        locs[code] = loc
    for row in menu_rows():
        if not db.scalar(select(Item).where(Item.customer_id == cust.customer_id, Item.code == row["code"])):
            db.add(Item(customer_id=cust.customer_id, code=row["code"], name=row["name"], category=row["category"],
                        price=Decimal(row["price"]), ext={}))
    for name, role, loc_code, login in STAFF:
        if not db.scalar(select(StaffUser).where(StaffUser.login == login)):
            db.add(StaffUser(customer_id=cust.customer_id, location_id=locs[loc_code].location_id if loc_code else None,
                             name=name, role=role, login=login))
    db.flush()
    return cust


if __name__ == "__main__":
    with session_factory()() as s:
        seed(s)
        s.commit()
    print("Seeded Kaveri Tiffin House (7 outlets, 12 menu items, 4 staff users).")
