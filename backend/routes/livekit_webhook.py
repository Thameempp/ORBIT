"""Verify LiveKit webhooks before applying SIP call status to the ledger."""

import asyncio
import os

from fastapi import APIRouter, HTTPException, Request, Response
from livekit import api

from services.call_reconciliation import apply_livekit_event
from services.outbound_store import OutboundStore
from services.sip_config import SIPSettings

router = APIRouter()


@router.post('/api/voice/livekit/status', status_code=204)
async def livekit_status(request: Request):
    key, secret = os.getenv('LIVEKIT_API_KEY'), os.getenv('LIVEKIT_API_SECRET')
    if not key or not secret:
        raise HTTPException(503, 'LiveKit credentials are required for webhooks.')
    token = request.headers.get('Authorization', '').removeprefix('Bearer ')
    body = bytearray()
    async for chunk in request.stream():
        body.extend(chunk)
        if len(body) > 65536:
            raise HTTPException(413, 'Webhook payload too large.')
    try:
        event = api.WebhookReceiver(api.TokenVerifier(key, secret)).receive(body.decode(), token)
    except Exception:
        raise HTTPException(403, 'Invalid LiveKit webhook signature.') from None
    if event.room.name.startswith('orbit-outbound-'):
        def apply():
            store = OutboundStore(SIPSettings.from_env(require_trunk=False, require_caller=False).state_db)
            apply_livekit_event(store, event)
        await asyncio.to_thread(apply)
    return Response(status_code=204)
