"""Identity keys (PR-1, FR-1.1): deterministic match on a consented phone only.

Phones are normalised to E.164 digits (India default), hashed with a per-deployment salt for
matching, and encrypted for display to roles that may see contacts.
"""

import base64
import hashlib
import hmac
import re
from datetime import datetime, timezone

from cryptography.fernet import Fernet
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import IdentityKey, Party


class InvalidPhone(ValueError):
    pass


def normalize_phone(raw: str, default_country: str = "91") -> str:
    """Return digits only with country code, e.g. '919876543210'."""
    digits = re.sub(r"\D", "", raw or "")
    if digits.startswith("00"):
        digits = digits[2:]
    if len(digits) == 11 and digits.startswith("0"):
        digits = digits[1:]
    if len(digits) == 10:
        digits = default_country + digits
    if not 11 <= len(digits) <= 15:
        raise InvalidPhone("not a valid phone number")
    return digits


def phone_hash(phone_e164: str) -> str:
    salt = get_settings().phone_salt.encode()
    return hmac.new(salt, phone_e164.encode(), hashlib.sha256).hexdigest()


def _fernet() -> Fernet:
    s = get_settings()
    key = s.field_encryption_key
    if not key:  # dev fallback: derive a key from the salt so local runs work without setup
        key = base64.urlsafe_b64encode(hashlib.sha256(("fernet:" + s.phone_salt).encode()).digest()).decode()
    return Fernet(key.encode())


def encrypt(value: str) -> str:
    return _fernet().encrypt(value.encode()).decode()


def decrypt(token: str) -> str:
    return _fernet().decrypt(token.encode()).decode()


def mask_phone(phone_e164: str) -> str:
    return f"+{phone_e164[:2]} ••••• {phone_e164[-3:]}"


def find_party_by_phone(db: Session, customer_id, phone_e164: str) -> Party | None:
    key = db.scalar(
        select(IdentityKey).where(
            IdentityKey.customer_id == customer_id,
            IdentityKey.key_type == "CONSENTED_PHONE",
            IdentityKey.key_hash == phone_hash(phone_e164),
        )
    )
    return db.get(Party, key.party_id) if key else None


def get_or_create_party_by_phone(
    db: Session, customer_id, phone_e164: str, verification_method: str, display_name: str | None = None
) -> tuple[Party, bool]:
    party = find_party_by_phone(db, customer_id, phone_e164)
    if party:
        if display_name and not party.display_name:
            party.display_name = display_name
        return party, False
    party = Party(customer_id=customer_id, party_type="PERSON", display_name=display_name, ext={})
    db.add(party)
    db.flush()
    db.add(
        IdentityKey(
            customer_id=customer_id,
            party_id=party.party_id,
            key_type="CONSENTED_PHONE",
            key_role="PRIMARY",
            key_hash=phone_hash(phone_e164),
            encrypted_value=encrypt(phone_e164),
            verified_at=datetime.now(timezone.utc) if verification_method == "WHATSAPP_INBOUND" else None,
            verification_method=verification_method,
        )
    )
    db.flush()
    return party, True


def phone_for_party(db: Session, party_id) -> str | None:
    key = db.scalar(
        select(IdentityKey).where(IdentityKey.party_id == party_id, IdentityKey.key_type == "CONSENTED_PHONE")
    )
    return decrypt(key.encrypted_value) if key else None
