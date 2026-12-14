# Context Edge

One platform (domain-neutral core + domain packs) that gives businesses AI that knows their customers,
with consent, human approvals and data ownership built in. This repo starts with the **restaurant working
prototype** of the Hospitality pack, on a simulated chain, **Kaveri Tiffin House** (7 outlets, Chennai and
Bengaluru). Design docs live outside the repo (BRD, TDD, build plan `restaurant_working_prototype_plan.md`).

## What runs today (week 1)
- Core schema (TDD §4A): customers, outlets, channels, guests (`parties`), hashed + encrypted phone
  identity keys, purpose-specific consent ledger, notes, orders, tickets, approvals, message log,
  quarantine pool, audit log, and JSONB logs (`raw_events`, `llm_traces`). pgvector enabled.
- WhatsApp opt-in: guest scans a bill / bag / table QR → WhatsApp opens with a code (`KTH-ADYAR-BAG`)
  → transactional + feedback consent recorded → marketing asked separately → optional preference note;
  allergy/health notes need their own consent. `STOP` revokes everything.
- Outbound gates on every message: consent per purpose, 24h service window, frequency caps.
- Mock Petpooja order feed (assumed payload shape, isolated in `app/hospitality/petpooja.py`):
  aggregator relay numbers go to quarantine, never to a guest profile.
- Swappable LLM client: `fake` (default), `anthropic` (Claude API), `bedrock` (Mumbai).

## Run it locally
Needs Python 3.12+ and a Postgres 16 with pgvector: either Neon (recommended for Harish) or Docker.

```bash
cp .env.example .env          # then edit .env (never commit it)
# Neon: DATABASE_URL=postgresql+psycopg://USER:PASSWORD@HOST/DBNAME?sslmode=require
# Docker instead: docker compose up -d db   (keeps the default DATABASE_URL)
cd backend
pip install -e ".[dev]"
alembic upgrade head          # creates the tables
python -m app.seed            # loads Kaveri Tiffin House
uvicorn app.main:app --reload # http://localhost:8000/docs
```

Try it without WhatsApp (fake sender):
```bash
curl -X POST localhost:8000/sim/whatsapp -H 'content-type: application/json' \
  -d '{"phone":"919800000001","text":"Hi! My code: KTH-ADYAR-BAG","name":"Asha"}'
curl -X POST localhost:8000/sim/whatsapp -H 'content-type: application/json' \
  -d '{"phone":"919800000001","button_id":"MKT_YES"}'
curl -X POST "localhost:8000/sim/orders/batch?n=200"
curl localhost:8000/sim/outbox
```

## Real WhatsApp (Meta Cloud API test number)
1. developers.facebook.com → create an app → add WhatsApp → note the test number's *Phone number ID*,
   a temporary/system-user *access token*, the *App secret*; add your own numbers as test recipients.
2. In `.env`: `WA_MODE=cloud`, `WA_PHONE_NUMBER_ID`, `WA_ACCESS_TOKEN`, `WA_APP_SECRET`, `WA_VERIFY_TOKEN`
   (any string you choose), `WA_BUSINESS_NUMBER` (the test number, digits only).
3. Expose the local API: `cloudflared tunnel --url http://localhost:8000` (or ngrok) and register
   `https://<tunnel>/webhooks/whatsapp` with the same verify token; subscribe to `messages`.
4. Open `http://localhost:8000/qr/ADYAR/bag` on your phone (or print it as a QR) and send the message.

Note: free-form replies only work inside WhatsApp's 24h window after the guest writes; later messages
(feedback, offers) need approved templates (week 4).

## Claude
Set `LLM_PROVIDER=anthropic` and `ANTHROPIC_API_KEY` in `.env` (or run `ant auth login`). The direct
Claude API runs outside India: fine for simulated data, switch to `LLM_PROVIDER=bedrock`
(`AWS_REGION=ap-south-1`, AWS credentials) before any real guest data.

## Tests
```bash
cd backend && TEST_DATABASE_URL=postgresql+psycopg://ce:ce@localhost:5432/contextedge_test pytest -q
```
Tests drop and recreate every table in `TEST_DATABASE_URL`; never point it at Neon's main branch.

## Layout
```
backend/app/core/          identity keys, consent ledger + gate, audit (domain-neutral)
backend/app/hospitality/   restaurant pack: WhatsApp opt-in flow, Petpooja ingest + simulator
backend/app/whatsapp/      Cloud API sender, webhook parsing, outbound gates
backend/app/llm/           swappable Claude client (fake | anthropic | bedrock)
backend/app/routers/       webhook + simulator endpoints
backend/alembic/           migrations
```

## Next (plan weeks 2–5)
Staff web app (captain card via SDI `#Guest#`, role-scoped), post-meal rating template, recovery
tickets with AI talking points and manager approvals, weekly owner briefing, demo script.
