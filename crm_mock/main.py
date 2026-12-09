import json
import os

from fastapi import FastAPI, Header, Request
from fastapi.responses import JSONResponse

from app.core.exceptions import InvalidSignatureError
from app.core.webhook_signature import verify_signature

app = FastAPI(title="CRM mock")
received: list[dict] = []
seen_events: set[str] = set()
state = {"requests": 0}


def secret() -> str:
    return os.environ.get("CRM_WEBHOOK_SECRET", "")


def fail_first() -> int:
    return int(os.environ.get("CRM_FAIL_FIRST", "0"))


@app.post("/webhooks/triage")
async def receive(
    request: Request,
    x_timestamp: str | None = Header(default=None),
    x_signature: str | None = Header(default=None),
    x_event_id: str | None = Header(default=None),
):
    state["requests"] += 1
    if state["requests"] <= fail_first():
        return JSONResponse({"detail": "simulated outage"}, status_code=503)
    body = await request.body()
    try:
        verify_signature(secret(), x_timestamp, x_signature, body)
    except InvalidSignatureError as exc:
        return JSONResponse({"detail": str(exc)}, status_code=401)
    event = json.loads(body)
    if x_event_id in seen_events:
        return {"status": "duplicate"}
    seen_events.add(x_event_id)
    received.append(event)
    return {"status": "stored"}


@app.get("/received")
async def list_received():
    return {"count": len(received), "events": received}


@app.post("/reset")
async def reset():
    received.clear()
    seen_events.clear()
    state["requests"] = 0
    return {"ok": True}
