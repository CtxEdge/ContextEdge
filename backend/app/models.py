"""Core data model (TDD §4A). Domain-neutral tables; pack-specific fields go in `ext` JSONB.

Every row carries `customer_id` (the tenant, e.g. one restaurant chain). The prototype runs
one shared database; production keeps the single-tenant option (D6) by deploying one stack per customer.
"""

import uuid
from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base


def _uuid() -> uuid.UUID:
    return uuid.uuid4()


class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


# --- Tenancy and structure -------------------------------------------------------------


class Customer(TimestampMixin, Base):
    """A business that buys Context Edge (a restaurant chain or hotel brand)."""

    __tablename__ = "customers"
    customer_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    code: Mapped[str] = mapped_column(String(32), unique=True)
    name: Mapped[str] = mapped_column(String(200))
    pack: Mapped[str] = mapped_column(String(40))  # e.g. hospitality.restaurant
    brand_voice: Mapped[dict] = mapped_column(JSONB, default=dict)
    ext: Mapped[dict] = mapped_column(JSONB, default=dict)


class Location(TimestampMixin, Base):
    """Brand / region / outlet hierarchy (restaurants: outlets)."""

    __tablename__ = "locations"
    location_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    customer_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("customers.customer_id"), index=True)
    parent_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("locations.location_id"))
    level: Mapped[str] = mapped_column(String(20))  # brand | region | location
    code: Mapped[str] = mapped_column(String(40))
    name: Mapped[str] = mapped_column(String(200))
    ext: Mapped[dict] = mapped_column(JSONB, default=dict)
    __table_args__ = (UniqueConstraint("customer_id", "code"),)


class Channel(Base):
    """Where an interaction came from; intermediaries keep their data in the quarantine pool."""

    __tablename__ = "channels"
    channel_id: Mapped[str] = mapped_column(String(40), primary_key=True)  # e.g. DINE_IN, ZOMATO
    kind: Mapped[str] = mapped_column(String(20))  # DIRECT | INTERMEDIARY
    commission_pct: Mapped[Decimal] = mapped_column(Numeric(5, 2), default=0)
    retention_policy: Mapped[str] = mapped_column(String(60), default="")


class StaffUser(TimestampMixin, Base):
    __tablename__ = "staff_users"
    staff_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    customer_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("customers.customer_id"), index=True)
    location_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("locations.location_id"))
    name: Mapped[str] = mapped_column(String(120))
    role: Mapped[str] = mapped_column(String(40))  # captain | outlet_manager | owner | marketing | dpo
    login: Mapped[str] = mapped_column(String(120), unique=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)


# --- Identity and consent (PR-1, PR-2, FR-1) -------------------------------------------


class Party(TimestampMixin, Base):
    """A person or organisation the customer serves (restaurants: a guest)."""

    __tablename__ = "parties"
    party_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    customer_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("customers.customer_id"), index=True)
    party_type: Mapped[str] = mapped_column(String(20), default="PERSON")
    display_name: Mapped[str | None] = mapped_column(String(120))
    ext: Mapped[dict] = mapped_column(JSONB, default=dict)


class IdentityKey(TimestampMixin, Base):
    """Deterministic identity only: a consented phone, stored as a salted hash plus encrypted value."""

    __tablename__ = "identity_keys"
    key_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    customer_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("customers.customer_id"))
    party_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("parties.party_id"), index=True)
    key_type: Mapped[str] = mapped_column(String(30))  # CONSENTED_PHONE
    key_role: Mapped[str] = mapped_column(String(10), default="PRIMARY")
    key_hash: Mapped[str] = mapped_column(String(64))
    encrypted_value: Mapped[str] = mapped_column(Text)
    consent_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("consent_ledger.consent_id"))
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    verification_method: Mapped[str | None] = mapped_column(String(30))  # WHATSAPP_INBOUND | OTP | STAFF_ENTRY
    __table_args__ = (UniqueConstraint("customer_id", "key_type", "key_hash"),)


class ConsentRecord(TimestampMixin, Base):
    """Purpose-specific consent ledger. A transactional consent never covers marketing."""

    __tablename__ = "consent_ledger"
    consent_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    customer_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("customers.customer_id"))
    party_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("parties.party_id"), index=True)
    channel: Mapped[str] = mapped_column(String(20))  # WHATSAPP | SMS | EMAIL
    purpose: Mapped[str] = mapped_column(String(30))  # TRANSACTIONAL | MARKETING | HEALTH_NOTES | ...
    capture_source: Mapped[str] = mapped_column(String(30))  # POS_COUNTER | BAG_QR | TABLE_QR | WHATSAPP ...
    location_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("locations.location_id"))
    scope_text: Mapped[str] = mapped_column(Text)
    granted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    __table_args__ = (Index("ix_consent_active", "party_id", "purpose", "channel", "is_active"),)


class PartyNote(TimestampMixin, Base):
    __tablename__ = "party_notes"
    note_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    customer_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("customers.customer_id"))
    party_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("parties.party_id"), index=True)
    text: Mapped[str] = mapped_column(Text)
    is_sensitive: Mapped[bool] = mapped_column(Boolean, default=False)
    consent_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("consent_ledger.consent_id"))
    visible_roles: Mapped[list] = mapped_column(JSONB, default=list)
    source: Mapped[str] = mapped_column(String(30), default="STAFF")


class QuarantineEntry(TimestampMixin, Base):
    """Intermediary relay numbers and alias contacts. Never joined to parties, never messaged."""

    __tablename__ = "quarantine_pool"
    entry_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    customer_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("customers.customer_id"))
    channel_id: Mapped[str] = mapped_column(ForeignKey("channels.channel_id"))
    key_hash: Mapped[str] = mapped_column(String(64))
    reference: Mapped[str] = mapped_column(String(80))  # e.g. order id
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


# --- Interactions ----------------------------------------------------------------------


class Item(Base):
    __tablename__ = "items"
    item_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    customer_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("customers.customer_id"))
    code: Mapped[str] = mapped_column(String(40))
    name: Mapped[str] = mapped_column(String(160))
    category: Mapped[str] = mapped_column(String(60), default="")
    price: Mapped[Decimal] = mapped_column(Numeric(10, 2), default=0)
    ext: Mapped[dict] = mapped_column(JSONB, default=dict)
    __table_args__ = (UniqueConstraint("customer_id", "code"),)


class Interaction(TimestampMixin, Base):
    """An order (restaurants) or a stay (hotels)."""

    __tablename__ = "interactions"
    interaction_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    customer_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("customers.customer_id"))
    party_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("parties.party_id"), index=True)
    location_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("locations.location_id"))
    channel_id: Mapped[str] = mapped_column(ForeignKey("channels.channel_id"))
    source_ref: Mapped[str] = mapped_column(String(80))  # e.g. Petpooja order id
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    net_value: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=0)
    ext: Mapped[dict] = mapped_column(JSONB, default=dict)
    __table_args__ = (UniqueConstraint("customer_id", "source_ref"),)


class InteractionItem(Base):
    __tablename__ = "interaction_items"
    line_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    interaction_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("interactions.interaction_id"), index=True)
    item_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("items.item_id"))
    name: Mapped[str] = mapped_column(String(160))
    quantity: Mapped[int] = mapped_column(Integer, default=1)
    amount: Mapped[Decimal] = mapped_column(Numeric(10, 2), default=0)


# --- Recovery and approvals (PR-4, FR-3) -----------------------------------------------


class Ticket(TimestampMixin, Base):
    __tablename__ = "tickets"
    ticket_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    customer_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("customers.customer_id"))
    party_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("parties.party_id"), index=True)
    location_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("locations.location_id"))
    interaction_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("interactions.interaction_id"))
    signal_type: Mapped[str] = mapped_column(String(30))  # LOW_RATING | COMPLAINT | ...
    source: Mapped[str] = mapped_column(String(30))
    respond_by: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    owner_role: Mapped[str] = mapped_column(String(40), default="outlet_manager")
    status: Mapped[str] = mapped_column(String(20), default="OPEN")
    ext: Mapped[dict] = mapped_column(JSONB, default=dict)


class Approval(TimestampMixin, Base):
    __tablename__ = "approvals"
    approval_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    customer_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("customers.customer_id"))
    ticket_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("tickets.ticket_id"))
    action_type: Mapped[str] = mapped_column(String(40))
    payload: Mapped[dict] = mapped_column(JSONB, default=dict)
    requested_by_runtime: Mapped[str] = mapped_column(String(40))
    approved_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("staff_users.staff_id"))
    decision: Mapped[str] = mapped_column(String(20), default="PENDING")
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


# --- Messaging -------------------------------------------------------------------------


class Message(TimestampMixin, Base):
    """Outbound and inbound message log; used for frequency caps and opt-out rate."""

    __tablename__ = "messages"
    message_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    customer_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("customers.customer_id"))
    party_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("parties.party_id"), index=True)
    direction: Mapped[str] = mapped_column(String(3))  # IN | OUT
    channel: Mapped[str] = mapped_column(String(20), default="WHATSAPP")
    purpose: Mapped[str | None] = mapped_column(String(30))
    template_id: Mapped[str | None] = mapped_column(String(80))
    consent_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("consent_ledger.consent_id"))
    body: Mapped[dict] = mapped_column(JSONB, default=dict)
    provider_message_id: Mapped[str | None] = mapped_column(String(120))
    status: Mapped[str] = mapped_column(String(20), default="QUEUED")
    runtime: Mapped[str] = mapped_column(String(40), default="core")


class ConversationState(Base):
    """Where each guest is in a scripted WhatsApp flow (opt-in, feedback)."""

    __tablename__ = "conversation_state"
    party_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("parties.party_id"), primary_key=True)
    flow: Mapped[str] = mapped_column(String(40))
    step: Mapped[str] = mapped_column(String(40))
    context: Mapped[dict] = mapped_column(JSONB, default=dict)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


# --- Logs (JSONB, Postgres only; Harish 2026-12-14: no MongoDB) ------------------------


class RawEvent(TimestampMixin, Base):
    """Inbound payloads exactly as received (mock Petpooja orders, WhatsApp webhooks)."""

    __tablename__ = "raw_events"
    event_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    customer_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("customers.customer_id"))
    source: Mapped[str] = mapped_column(String(40))  # petpooja | whatsapp
    payload: Mapped[dict] = mapped_column(JSONB)
    processed: Mapped[bool] = mapped_column(Boolean, default=False)
    error: Mapped[str | None] = mapped_column(Text)


class LlmTrace(TimestampMixin, Base):
    __tablename__ = "llm_traces"
    trace_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    customer_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("customers.customer_id"))
    task: Mapped[str] = mapped_column(String(60))
    provider: Mapped[str] = mapped_column(String(20))
    model: Mapped[str] = mapped_column(String(80))
    input_tokens: Mapped[int] = mapped_column(Integer, default=0)
    output_tokens: Mapped[int] = mapped_column(Integer, default=0)
    latency_ms: Mapped[int] = mapped_column(Integer, default=0)
    stop_reason: Mapped[str | None] = mapped_column(String(30))
    response: Mapped[dict] = mapped_column(JSONB, default=dict)


class AuditLog(TimestampMixin, Base):
    """Who did what to which record. Values are not copied here, only references."""

    __tablename__ = "audit_log"
    audit_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    customer_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("customers.customer_id"))
    actor: Mapped[str] = mapped_column(String(80))  # staff id, "guest", "system", runtime name
    action: Mapped[str] = mapped_column(String(60))
    entity: Mapped[str] = mapped_column(String(40))
    entity_id: Mapped[str] = mapped_column(String(80))
    detail: Mapped[dict] = mapped_column(JSONB, default=dict)
