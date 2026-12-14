"""Restaurant opt-in over WhatsApp (FR-1.3, FR-1.4, FR-1.5; BRD B5A.1).

A guest scans the bill, bag or table QR, which opens WhatsApp with a prefilled code such as
`KTH-ADYAR-BAG`. Messaging us first makes the phone a verified, guest-given contact. We then ask
for each purpose separately: transactional is implied by the guest's own message about the order;
marketing and health notes are asked explicitly.
"""

import re

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import consent
from app.core.audit import audit
from app.core.identity import get_or_create_party_by_phone, normalize_phone
from app.models import ConversationState, Customer, Location, Message, PartyNote
from app.whatsapp import outbound
from app.whatsapp.inbound import Inbound
from app.whatsapp.sender import buttons, text

CODE_RE = re.compile(r"\b([A-Z]{2,6})-([A-Z0-9]{2,20})-(BAG|BILL|TABLE)\b")
SOURCE = {"BAG": "BAG_QR", "BILL": "BILL_QR", "TABLE": "TABLE_QR"}
STOP_WORDS = {"STOP", "UNSUBSCRIBE", "OPT OUT", "OPTOUT"}
SENSITIVE_RE = re.compile(r"allerg|diabet|gluten|celiac|coeliac|lactose|nut\b|nuts|peanut|shellfish|medical|pregnan", re.I)


def _state(db: Session, party_id) -> ConversationState | None:
    return db.get(ConversationState, party_id)


def _set_state(db: Session, party_id, flow: str, step: str, **ctx) -> None:
    st = _state(db, party_id)
    if st is None:
        db.add(ConversationState(party_id=party_id, flow=flow, step=step, context=ctx))
    else:
        st.flow, st.step, st.context = flow, step, {**(st.context or {}), **ctx}
    db.flush()


def _reply(db, customer, party, payload):
    return outbound.send(db, customer_id=customer.customer_id, party_id=party.party_id,
                         purpose="SERVICE_REPLY", payload=payload)


def handle(db: Session, msg: Inbound, default_customer_code: str) -> None:
    phone = normalize_phone(msg.wa_id)
    code_match = CODE_RE.search(msg.text.upper()) if msg.kind == "text" else None
    customer_code = code_match.group(1) if code_match else default_customer_code
    customer = db.scalar(select(Customer).where(Customer.code == customer_code)) or \
        db.scalar(select(Customer).where(Customer.code == default_customer_code))
    if customer is None:
        return
    party, created = get_or_create_party_by_phone(db, customer.customer_id, phone, "WHATSAPP_INBOUND",
                                                  display_name=msg.profile_name)
    db.add(Message(customer_id=customer.customer_id, party_id=party.party_id, direction="IN",
                   body={"kind": msg.kind, "text": msg.text, "button_id": msg.button_id},
                   provider_message_id=msg.message_id, status="RECEIVED"))
    db.flush()

    word = msg.text.strip().upper()
    if msg.kind == "text" and word in STOP_WORDS:
        consent.revoke(db, customer_id=customer.customer_id, party_id=party.party_id)
        _set_state(db, party.party_id, "idle", "stopped")
        _reply(db, customer, party, text("You're unsubscribed. We won't message you again unless you write to us."))
        return

    if code_match:
        return _start_optin(db, customer, party, code_match)

    st = _state(db, party.party_id)
    step = st.step if st and st.flow == "optin" else None
    if step == "await_marketing" and msg.kind == "button":
        return _on_marketing(db, customer, party, st, msg.button_id == "MKT_YES")
    if step == "await_notes" and msg.kind == "text":
        return _on_notes(db, customer, party, st, msg.text.strip())
    if step == "await_health" and msg.kind == "button":
        return _on_health(db, customer, party, st, msg.button_id == "HEALTH_YES")
    # Anything else goes to staff; no general-purpose AI chat on WhatsApp (Meta policy, TDD §6A).
    _reply(db, customer, party, text(f"Thanks for your message. The {customer.name} team will get back to you."))


def _start_optin(db, customer, party, m):
    outlet_code, source = m.group(2), SOURCE[m.group(3)]
    outlet = db.scalar(select(Location).where(Location.customer_id == customer.customer_id, Location.code == outlet_code))
    location_id = outlet.location_id if outlet else None
    consent.grant(db, customer_id=customer.customer_id, party_id=party.party_id, purpose="TRANSACTIONAL",
                  capture_source=source, location_id=location_id)
    consent.grant(db, customer_id=customer.customer_id, party_id=party.party_id, purpose="FEEDBACK",
                  capture_source=source, location_id=location_id)
    _set_state(db, party.party_id, "optin", "await_marketing",
               source=source, location_id=str(location_id) if location_id else None)
    place = outlet.name if outlet else customer.name
    _reply(db, customer, party, buttons(
        f"Welcome to {place}! You'll get updates about this order and one short feedback "
        "question. Would you also like offers and new-menu news? (max 2 a week, reply STOP any time)",
        [("MKT_YES", "Yes, send offers"), ("MKT_NO", "No thanks")]))


def _on_marketing(db, customer, party, st, yes: bool):
    if yes:
        consent.grant(db, customer_id=customer.customer_id, party_id=party.party_id, purpose="MARKETING",
                      capture_source=st.context.get("source", "WHATSAPP"), location_id=st.context.get("location_id"))
    _set_state(db, party.party_id, "optin", "await_notes")
    _reply(db, customer, party, text(
        "Noted. Anything our team should remember for next time? e.g. 'Jain, no onion-garlic' or "
        "'extra chutney'. Reply with a note, or SKIP."))


def _on_notes(db, customer, party, st, note: str):
    if note.upper() == "SKIP" or not note:
        _set_state(db, party.party_id, "optin", "done")
        _reply(db, customer, party, text("All set. Thank you!"))
        return
    if SENSITIVE_RE.search(note):
        _set_state(db, party.party_id, "optin", "await_health", pending_note=note)
        _reply(db, customer, party, buttons(
            "This looks like a health or allergy note. May we store it so staff can serve you safely? "
            "Only staff serving you will see it.",
            [("HEALTH_YES", "Yes, store it"), ("HEALTH_NO", "Don't store")]))
        return
    db.add(PartyNote(customer_id=customer.customer_id, party_id=party.party_id, text=note[:500],
                     is_sensitive=False, visible_roles=["captain", "outlet_manager"], source="GUEST_WHATSAPP"))
    audit(db, customer.customer_id, "guest", "note.add", "party", party.party_id, {"sensitive": False})
    _set_state(db, party.party_id, "optin", "done")
    _reply(db, customer, party, text("Saved. See you soon!"))


def _on_health(db, customer, party, st, yes: bool):
    note = (st.context or {}).get("pending_note", "")
    if yes and note:
        rec = consent.grant(db, customer_id=customer.customer_id, party_id=party.party_id, purpose="HEALTH_NOTES",
                            capture_source="WHATSAPP")
        db.add(PartyNote(customer_id=customer.customer_id, party_id=party.party_id, text=note[:500],
                         is_sensitive=True, consent_id=rec.consent_id, visible_roles=["captain", "outlet_manager"],
                         source="GUEST_WHATSAPP"))
        audit(db, customer.customer_id, "guest", "note.add", "party", party.party_id, {"sensitive": True})
        reply = "Stored. Thank you for telling us."
    else:
        reply = "Okay, we haven't stored it."
    _set_state(db, party.party_id, "optin", "done", pending_note=None)
    _reply(db, customer, party, text(reply))
