from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import PlainTextResponse
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import get_db
from app.hospitality import optin
from app.models import RawEvent
from app.whatsapp.inbound import parse, verify_signature

router = APIRouter(prefix="/webhooks/whatsapp", tags=["whatsapp"])


@router.get("", response_class=PlainTextResponse)
def verify(mode: str = Query(alias="hub.mode"), token: str = Query(alias="hub.verify_token"),
           challenge: str = Query(alias="hub.challenge")):
    """Meta calls this once when you register the webhook URL."""
    if mode == "subscribe" and token == get_settings().wa_verify_token:
        return challenge
    raise HTTPException(403, "verification failed")


@router.post("")
async def receive(request: Request, db: Session = Depends(get_db)):
    raw = await request.body()
    if not verify_signature(get_settings().wa_app_secret, raw, request.headers.get("X-Hub-Signature-256")):
        raise HTTPException(401, "bad signature")
    payload = await request.json()
    db.add(RawEvent(source="whatsapp", payload=payload, processed=True))
    process(db, payload)
    return {"ok": True}


def process(db: Session, payload: dict) -> int:
    msgs = parse(payload)
    for m in msgs:
        optin.handle(db, m, get_settings().default_customer_code)
    return len(msgs)
