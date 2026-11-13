"""Local workspace summary. Never returns provider secrets or OAuth tokens."""

import asyncio
import os
from datetime import datetime, time as day_time
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException

from database import database_path
from models import DELIVERY_STATES
from routes.calls import require_api_token
from services.automation_store import AutomationStore
from services.google_auth import GoogleSettings
from services.google_oauth import connect_url
from services.outbound_store import OutboundStore
from services.scheduler import automation_status
from services.sip_config import SIPSettings

router = APIRouter(prefix="/api/v1/workspace", tags=["Workspace"], dependencies=[Depends(require_api_token)])


def summary():
    google = GoogleSettings.from_env()
    reminders = AutomationStore(database_path())
    with reminders.connection() as db:
        states = {row["state"]: row["n"] for row in db.execute("SELECT state, COUNT(*) AS n FROM automation_notifications GROUP BY state")}
        counts = {status: sum(states.get(state, 0) for state in names) for status, names in DELIVERY_STATES.items()}
    sip = SIPSettings.from_env(require_trunk=False, require_caller=False)
    calls = OutboundStore(sip.state_db)
    today = datetime.combine(datetime.now(ZoneInfo(google.timezone)).date(), day_time(), tzinfo=ZoneInfo(google.timezone)).timestamp()
    with calls.connection() as db:
        today_calls = db.execute("SELECT COUNT(*) FROM outbound_sessions WHERE created>=?", (today,)).fetchone()[0]
    return {"timezone": google.timezone, "owner_phone": google.owner_phone,
            "reminder_counts": counts, "calls_today": today_calls,
            "recent_calls": calls.list_sessions(limit=5)["calls"], "automation": automation_status(),
            "google_connect_url": connect_url(),
            "voice": {"llm_model": os.getenv("LIVEKIT_LLM_MODEL", "google/gemini-3.5-flash-lite"),
                      "stt_model": os.getenv("LIVEKIT_STT_MODEL", "elevenlabs/scribe_v2_realtime")}}


@router.get("")
async def workspace():
    try:
        return await asyncio.to_thread(summary)
    except (ValueError, RuntimeError) as error:
        raise HTTPException(503, str(error)) from None
