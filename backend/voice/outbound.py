"""Worker-owned SIP dialing, using the same dispatch pattern as the hotel app."""

import asyncio
import json
import logging
import time
from collections.abc import Mapping
from dataclasses import dataclass

from google.protobuf.duration_pb2 import Duration
from livekit import api

from config import validate_phone_number
from services.outbound_store import OutboundStore
from services.phone_verification import require_verified_recipient
from services.sip_config import SIPSettings

logger = logging.getLogger("orbit.worker")


@dataclass(frozen=True)
class OutboundCall:
    session_id: str
    participant_identity: str
    greeting: str
    reminder_context: tuple[dict, ...] = ()


def outbound_metadata(raw: str) -> dict | None:
    try:
        value = json.loads(raw or "{}")
    except (ValueError, TypeError):
        return None
    if not isinstance(value, dict) or value.get("direction") != "outbound":
        return None
    if not isinstance(value.get("session_id"), str) or not value["session_id"].startswith("ses_"):
        raise ValueError("Outbound metadata requires a saved session ID.")
    value["phone_number"] = validate_phone_number(value.get("phone_number"))
    return value


async def place_outbound_call(ctx, metadata: dict) -> OutboundCall | None:
    """Claim the saved job once, verify the destination, then await SIP answer."""
    settings = SIPSettings.from_env()
    store = await asyncio.to_thread(OutboundStore, settings.state_db)
    session_id = metadata["session_id"]
    data = await asyncio.to_thread(
        store.claim, session_id, room_name=ctx.room.name, phone_number=metadata["phone_number"],
    )
    if data is None:
        # A duplicate job must not disconnect the first job's telephone call.
        return None
    identity = data["participant_identity"]
    dial_started = False
    disconnected_at = None

    async def close_phone_room():
        try:
            await ctx.api.room.delete_room(api.DeleteRoomRequest(room=ctx.room.name))
        except Exception:
            logger.warning('Failed SIP room cleanup session_id=%s', session_id)
            return False
        return True

    async def cleanup(*_):
        current = await asyncio.to_thread(store.session, session_id)
        if current and current['status'] in {'active', 'dialing'}:
            if disconnected_at or dial_started and await close_phone_room():
                await asyncio.to_thread(store.provider_event, room=ctx.room.name, participant=identity,
                                        status='ended', occurred_at=disconnected_at)
            else:
                await asyncio.to_thread(store.update_session, session_id, 'unknown' if dial_started else 'failed')

    ctx.add_shutdown_callback(cleanup)

    @ctx.room.on("participant_disconnected")
    def disconnected(participant):
        nonlocal disconnected_at
        if participant.identity == identity:
            disconnected_at = time.time()
            ctx.shutdown(reason="Telephone participant disconnected")

    try:
        if (data["trunk_id"] != settings.trunk_id or data["caller"] != settings.caller
                or data.get("provider", "twilio") != settings.provider):
            raise ValueError("Worker SIP configuration differs from the dispatched call.")
        await require_verified_recipient(metadata["phone_number"], trial_mode=settings.trial_mode)
        await ctx.connect()
        current = await asyncio.to_thread(store.session, session_id)
        if not current or current["status"] != "dialing":
            return None
        dial_started = True
        await asyncio.to_thread(store.update_session, session_id, dial_started_at=time.time())
        participant = await ctx.api.sip.create_sip_participant(
            api.CreateSIPParticipantRequest(
                room_name=ctx.room.name,
                sip_trunk_id=settings.trunk_id,
                sip_call_to=metadata["phone_number"],
                sip_number=settings.caller,
                participant_identity=identity,
                participant_name="Phone caller",
                krisp_enabled=False,
                wait_until_answered=True,
                ringing_timeout=Duration(seconds=data["ringing_seconds"]),
                max_call_duration=Duration(seconds=data["max_call_seconds"]),
            ), timeout=data["ringing_seconds"] + 20,
        )
        remote = await asyncio.wait_for(ctx.wait_for_participant(identity=identity), timeout=10)
        attributes = getattr(remote, 'attributes', {})
        carrier_id = attributes.get('sip.twilio.callSid') if isinstance(attributes, Mapping) else None
        await asyncio.to_thread(
            store.update_session, session_id, "active", sip_call_id=participant.sip_call_id,
            sip_participant_id=participant.participant_id, answered_at=time.time(),
            **({'twilio_call_sid': carrier_id} if carrier_id else {}),
        )
        logger.info("Outbound telephone answered session_id=%s", session_id)
        return OutboundCall(session_id, identity, data["greeting"], tuple(data.get("reminder_context", [])))
    except BaseException as error:
        gone = dial_started and await close_phone_room()
        await asyncio.to_thread(store.update_session, session_id, "unknown" if dial_started and not gone else "failed", error=(
            "SIP dial failed; check LiveKit Telephony and carrier SIP logs." if dial_started
            else "Worker preflight failed; check recipient verification and SIP configuration."
        ))
        logger.warning("Outbound worker failed session_id=%s stage=%s", session_id, "dial" if dial_started else "preflight")
        if isinstance(error, (asyncio.CancelledError, KeyboardInterrupt, SystemExit)):
            raise
        ctx.shutdown(reason="Outbound call could not connect")
        return None


