"""Verify a destination and dispatch Orbit; the voice worker owns SIP dialing."""

import asyncio
import hashlib
import json
import logging
from uuid import uuid4

from livekit import api

from config import validate_phone_number
from services.call_store import DEDUP_SECONDS
from services.outbound_store import OutboundStore, session_response
from services.phone_verification import require_verified_recipient
from services.sip_config import SIPSettings
from voice.opening import DEFAULT_GREETING

logger = logging.getLogger("orbit.sip")


def call_scope(settings):
    return f'livekit-sip:{settings.provider}:{settings.url}:'


def outbound_request_id(settings, idempotency_key):
    return hashlib.sha256((call_scope(settings) + idempotency_key).encode()).hexdigest()


async def initiate_sip_call(to_number: str, *, idempotency_key: str, greeting: str = DEFAULT_GREETING,
                            reminder_context: list[dict] | None = None,
                            recipient_cooldown_seconds: int = DEDUP_SECONDS) -> dict:
    """Return a connecting session after dispatch acceptance, never claim answer."""
    number = validate_phone_number(to_number)
    if not isinstance(idempotency_key, str) or not idempotency_key.strip() or len(idempotency_key) > 128:
        raise ValueError("idempotency_key must contain 1 to 128 characters.")
    if not isinstance(greeting, str) or not greeting.strip() or len(greeting) > 400:
        raise ValueError("greeting must contain 1 to 400 characters.")
    if reminder_context is not None and (
        not isinstance(reminder_context, list) or len(reminder_context) > 10
        or not all(isinstance(item, dict) for item in reminder_context)
        or len(json.dumps(reminder_context)) > 20000
    ):
        raise ValueError("Reminder context must contain at most 10 small notification objects.")
    settings = SIPSettings.from_env()
    scope = call_scope(settings)

    def digest(value):
        return hashlib.sha256(value.encode()).hexdigest()

    request_id = outbound_request_id(settings, idempotency_key)
    recipient = digest(scope + number)
    parameters = [number, settings.trunk_id, settings.caller, settings.agent_name,
                  settings.ringing_seconds, settings.max_call_seconds, greeting]
    if reminder_context:
        parameters.append(reminder_context)
    payload = digest(json.dumps(parameters))
    # Read the selected carrier's verification records.
    await require_verified_recipient(number, trial_mode=settings.trial_mode)
    store = await asyncio.to_thread(OutboundStore, settings.state_db)
    session_id = "ses_" + uuid4().hex
    room = "orbit-outbound-" + session_id
    identity = "phone-" + uuid4().hex[:16]
    data = {"room_name": room, "participant_identity": identity, "phone_number": number,
            "greeting": greeting.strip(), "trunk_id": settings.trunk_id, "caller": settings.caller,
            "provider": settings.provider,
            "ringing_seconds": settings.ringing_seconds, "max_call_seconds": settings.max_call_seconds}
    if reminder_context:
        data["reminder_context"] = reminder_context
    cached = await asyncio.to_thread(store.reserve_session, session_id, request_id, recipient, payload, data,
                                    batch_id=idempotency_key if reminder_context and idempotency_key.startswith('auto_') else None,
                                    recipient_cooldown_seconds=recipient_cooldown_seconds)
    if cached:
        current = await asyncio.to_thread(store.session, cached["session_id"])
        return {**cached, **(session_response(current) if current else {}), "deduplicated": True}
    lk = None
    try:
        lk = api.LiveKitAPI(url=settings.url, api_key=settings.api_key, api_secret=settings.api_secret)
        # No SIP call is made by this API process. Named worker dispatch creates
        # the room, connects the agent, and invokes CreateSIPParticipant itself.
        dispatch = await lk.agent_dispatch.create_dispatch(api.CreateAgentDispatchRequest(
            agent_name=settings.agent_name, room=room,
            metadata=json.dumps({"direction": "outbound", "session_id": session_id,
                                 "phone_number": number, "participant_identity": identity}),
        ))
        await asyncio.to_thread(store.update_session, session_id, dispatch_id=dispatch.id)
        current = await asyncio.to_thread(store.session, session_id)
        result = {"success": True, "mode": "livekit_sip", "provider": settings.provider, **session_response(current)}
        await asyncio.to_thread(store.accept, request_id, result)
        logger.info("Outbound job dispatched session_id=%s", session_id)
        return {**result, "deduplicated": False}
    except BaseException as error:
        preclaim = await asyncio.to_thread(store.dispatch_failed, session_id, request_id)
        if lk and preclaim:
            try:
                await lk.room.delete_room(api.DeleteRoomRequest(room=room))
            except Exception:
                logger.warning('Could not delete the unclaimed SIP room session_id=%s', session_id)
        if isinstance(error, (asyncio.CancelledError, KeyboardInterrupt, SystemExit)):
            raise
        logger.warning("Outbound dispatch failed session_id=%s", session_id)
        raise RuntimeError(f"Dispatch outcome uncertain for {session_id}. Inspect LiveKit logs before retrying.") from None
    finally:
        if lk:
            try:
                await lk.aclose()
            except Exception:
                logger.warning("Closing LiveKit API client failed session_id=%s", session_id)


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("recipient", help="Verified destination in E.164 format")
    parser.add_argument("--idempotency-key", required=True)
    parser.add_argument("--greeting", default=DEFAULT_GREETING)
    args = parser.parse_args()
    try:
        print(json.dumps(asyncio.run(initiate_sip_call(
            args.recipient, idempotency_key=args.idempotency_key, greeting=args.greeting,
        )), indent=2))
    except (ValueError, RuntimeError) as error:
        parser.exit(1, f"Call not dispatched: {error}\n")
