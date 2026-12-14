import hashlib
import hmac
import json

from sqlalchemy import func, select

from app.config import get_settings
from app.llm import client as llm
from app.models import LlmTrace
from app.whatsapp.inbound import build_text_webhook, parse, verify_signature


def test_webhook_verification(client):
    ok = client.get("/webhooks/whatsapp", params={"hub.mode": "subscribe", "hub.verify_token": "test-token",
                                                  "hub.challenge": "42"})
    assert ok.status_code == 200 and ok.text == "42"
    bad = client.get("/webhooks/whatsapp", params={"hub.mode": "subscribe", "hub.verify_token": "nope",
                                                   "hub.challenge": "42"})
    assert bad.status_code == 403


def test_webhook_post_runs_optin(client, sender):
    r = client.post("/webhooks/whatsapp", json=build_text_webhook("919876500005", "KTH-ADYAR-BAG"))
    assert r.status_code == 200 and sender.sent


def test_signature_check():
    body = json.dumps({"a": 1}).encode()
    sig = "sha256=" + hmac.new(b"secret", body, hashlib.sha256).hexdigest()
    assert verify_signature("secret", body, sig)
    assert not verify_signature("secret", body, "sha256=deadbeef")
    assert not verify_signature("secret", body, None)


def test_parse_button_template_reply():
    payload = {"entry": [{"changes": [{"value": {"messages": [
        {"from": "919876500006", "id": "w1", "type": "button", "button": {"payload": "MKT_YES", "text": "Yes"}}]}}]}]}
    [m] = parse(payload)
    assert m.kind == "button" and m.button_id == "MKT_YES"


def test_fake_llm_writes_trace(db):
    assert get_settings().llm_provider == "fake"
    out = llm.run(db, customer_id=None, task="test", system="s", prompt="hello",
                  schema={"type": "object", "properties": {"points": {"type": "array"}}})
    assert json.loads(out)["points"]
    db.flush()
    assert db.scalar(select(func.count()).select_from(LlmTrace)) == 1
