"""WhatsApp senders. `fake` records messages only (no network); `cloud` calls Meta's WhatsApp Cloud API."""

import uuid

import httpx

from app.config import get_settings


class FakeSender:
    mode = "fake"

    def __init__(self) -> None:
        self.sent: list[dict] = []

    def send(self, to: str, payload: dict) -> str:
        self.sent.append({"to": to, **payload})
        return f"fake-{uuid.uuid4().hex[:12]}"


class CloudSender:
    mode = "cloud"

    def __init__(self) -> None:
        s = get_settings()
        if not (s.wa_phone_number_id and s.wa_access_token):
            raise RuntimeError("WA_MODE=cloud needs WA_PHONE_NUMBER_ID and WA_ACCESS_TOKEN")
        self.url = f"https://graph.facebook.com/{s.wa_graph_version}/{s.wa_phone_number_id}/messages"
        self.headers = {"Authorization": f"Bearer {s.wa_access_token}"}

    def send(self, to: str, payload: dict) -> str:
        body = {"messaging_product": "whatsapp", "recipient_type": "individual", "to": to, **payload}
        r = httpx.post(self.url, json=body, headers=self.headers, timeout=15)
        r.raise_for_status()
        return r.json()["messages"][0]["id"]


_sender = None


def get_sender():
    global _sender
    if _sender is None:
        _sender = CloudSender() if get_settings().wa_mode == "cloud" else FakeSender()
    return _sender


def set_sender(sender) -> None:
    """Used by tests."""
    global _sender
    _sender = sender


def text(body: str) -> dict:
    return {"type": "text", "text": {"body": body, "preview_url": False}}


def buttons(body: str, options: list[tuple[str, str]]) -> dict:
    """Up to 3 reply buttons: [(id, title<=20 chars)]."""
    return {
        "type": "interactive",
        "interactive": {
            "type": "button",
            "body": {"text": body},
            "action": {"buttons": [{"type": "reply", "reply": {"id": i, "title": t[:20]}} for i, t in options]},
        },
    }


def template(name: str, params: list[str], language: str = "en") -> dict:
    comps = [{"type": "body", "parameters": [{"type": "text", "text": p} for p in params]}] if params else []
    return {"type": "template", "template": {"name": name, "language": {"code": language}, "components": comps}}
