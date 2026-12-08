"""Signed trial status callbacks and the existing inbound greeting demo."""

import asyncio
import logging
import re
from urllib.parse import parse_qsl

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import Response
from starlette.datastructures import FormData
from twilio.request_validator import RequestValidator
from twilio.twiml.voice_response import VoiceResponse

from config import TrialVoiceSettings
from services.call_store import CALL_STATUSES, CallStore

router = APIRouter()
logger = logging.getLogger("orbit.twilio")
TRIAL_DOCS = "https://www.twilio.com/docs/usage/trials/try-out-voice"


@router.get("/api/voice/twilio/capabilities")
async def capabilities():
    return {
        "mode": "trial_template",
        "conversational": False,
        "custom_outbound_webhooks": False,
        "reason": (
            "The trial outbound Calls API documentation requires predefined Voice "
            "template URLs. Custom greetings and Orbit LLM conversations are unavailable."
        ),
        "documentation": TRIAL_DOCS,
        "sip_outbound": {
            "mode": "livekit_sip",
            "workflow": "verified_recipient_then_worker_dispatch",
            "endpoint": "/api/v1/outbound-calls",
            "requires_configured_trunk": True,
        },
    }


async def validated_form(request: Request):
    try:
        settings = TrialVoiceSettings.from_env()
    except ValueError:
        raise HTTPException(503, "Twilio configuration is incomplete or invalid.") from None
    if not settings.public_base_url:
        raise HTTPException(503, "TWILIO_PUBLIC_BASE_URL is required for signed webhooks.")
    signature = request.headers.get("X-Twilio-Signature", "")
    if not signature:
        raise HTTPException(403, "Missing Twilio signature.")
    if request.headers.get("content-type", "").split(";", 1)[0].strip() != "application/x-www-form-urlencoded":
        raise HTTPException(415, "Expected a Twilio form-encoded request.")
    body = bytearray()
    async for chunk in request.stream():
        body.extend(chunk)
        if len(body) > 65536:
            raise HTTPException(413, "Webhook payload too large.")
    try:
        form = FormData(parse_qsl(body.decode("utf-8"), keep_blank_values=True, max_num_fields=200))
    except (UnicodeError, ValueError):
        raise HTTPException(400, "Invalid webhook form.") from None
    # The configured external origin handles HTTPS tunnels without trusting
    # client-controlled Host or X-Forwarded-* headers. Preserve the raw query.
    url = settings.public_base_url + request.url.path
    if request.url.query:
        url += "?" + request.url.query
    if not RequestValidator(settings.auth_token).validate(url, form, signature):
        raise HTTPException(403, "Invalid Twilio signature.")
    if form.getlist("AccountSid") != [settings.account_sid]:
        raise HTTPException(403, "Unexpected Twilio account.")
    if len(form.getlist("CallSid")) != 1 or not re.fullmatch(r"CA[0-9a-fA-F]{32}", form.get("CallSid", "")):
        raise HTTPException(400, "Invalid Call SID.")
    return settings, form


@router.post("/api/voice/twilio/status", status_code=204)
async def twilio_status(request: Request):
    settings, form = await validated_form(request)
    status = form.get("CallStatus", "")
    if len(form.getlist("CallStatus")) != 1 or status not in CALL_STATUSES:
        raise HTTPException(400, "Invalid call status.")
    call_sid = form["CallSid"]

    def save():
        CallStore(settings.state_db).update_status(call_sid, status)
        from services.call_reconciliation import apply_twilio_status
        from services.outbound_store import OutboundStore
        from services.sip_config import SIPSettings

        try:
            sip = SIPSettings.from_env(require_trunk=False, require_caller=False)
        except ValueError:
            return  # The legacy Programmable Voice route also runs without LiveKit.
        apply_twilio_status(OutboundStore(sip.state_db), call_sid, status)

    await asyncio.to_thread(save)
    logger.info("Trial call status call_sid=%s status=%s", call_sid, status)
    return Response(status_code=204)


@router.post("/twilio/voice")
async def twilio_voice(request: Request):
    """Existing inbound demo only; never used as an outbound trial URL."""
    await validated_form(request)
    response = VoiceResponse()
    response.say("Hello! This is Orbit.")
    response.hangup()
    return Response(content=str(response), media_type="application/xml")
