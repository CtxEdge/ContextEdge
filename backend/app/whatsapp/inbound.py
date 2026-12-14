"""Parse Meta WhatsApp Cloud API webhook payloads into simple inbound messages."""

import hashlib
import hmac
from dataclasses import dataclass


@dataclass
class Inbound:
    wa_id: str  # sender phone, digits with country code
    message_id: str
    kind: str  # text | button | other
    text: str = ""
    button_id: str = ""
    profile_name: str | None = None


def verify_signature(app_secret: str, raw_body: bytes, header: str | None) -> bool:
    if not app_secret:
        return True  # fake/dev mode: no app secret configured
    if not header or not header.startswith("sha256="):
        return False
    expected = hmac.new(app_secret.encode(), raw_body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, header.removeprefix("sha256="))


def parse(payload: dict) -> list[Inbound]:
    out: list[Inbound] = []
    for entry in payload.get("entry", []):
        for change in entry.get("changes", []):
            value = change.get("value", {})
            names = {c.get("wa_id"): c.get("profile", {}).get("name") for c in value.get("contacts", [])}
            for m in value.get("messages", []):
                wa_id, mtype = m.get("from", ""), m.get("type")
                base = dict(wa_id=wa_id, message_id=m.get("id", ""), profile_name=names.get(wa_id))
                if mtype == "text":
                    out.append(Inbound(kind="text", text=m.get("text", {}).get("body", ""), **base))
                elif mtype == "interactive" and m.get("interactive", {}).get("type") == "button_reply":
                    reply = m["interactive"]["button_reply"]
                    out.append(Inbound(kind="button", button_id=reply.get("id", ""), text=reply.get("title", ""), **base))
                elif mtype == "button":  # quick-reply button on a template message
                    b = m.get("button", {})
                    out.append(Inbound(kind="button", button_id=b.get("payload", ""), text=b.get("text", ""), **base))
                else:
                    out.append(Inbound(kind="other", **base))
    return out


def build_text_webhook(wa_id: str, body: str, name: str = "Guest", msg_id: str = "wamid.test") -> dict:
    """A minimal webhook payload in Meta's shape; used by the simulator and tests."""
    return {"object": "whatsapp_business_account", "entry": [{"changes": [{"field": "messages", "value": {
        "messaging_product": "whatsapp",
        "contacts": [{"wa_id": wa_id, "profile": {"name": name}}],
        "messages": [{"from": wa_id, "id": msg_id, "type": "text", "text": {"body": body}}]}}]}]}


def build_button_webhook(wa_id: str, button_id: str, title: str = "", msg_id: str = "wamid.btn") -> dict:
    return {"object": "whatsapp_business_account", "entry": [{"changes": [{"field": "messages", "value": {
        "messaging_product": "whatsapp",
        "contacts": [{"wa_id": wa_id, "profile": {"name": "Guest"}}],
        "messages": [{"from": wa_id, "id": msg_id, "type": "interactive",
                      "interactive": {"type": "button_reply", "button_reply": {"id": button_id, "title": title}}}]}}]}]}
