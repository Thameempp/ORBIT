"""Outbound trial Voice templates. These run Twilio demos, not Orbit conversations."""

import asyncio
import hashlib
import json
import logging
from uuid import uuid4

from twilio.base.exceptions import TwilioRestException
from twilio.http.http_client import TwilioHttpClient
from twilio.rest import Client

from config import TrialVoiceSettings, validate_phone_number
from services.call_store import CallStore

logger = logging.getLogger("orbit.calls")


class TrialCapabilityError(ValueError):
    """Behavior not documented for trial outbound calls."""


class CallInitiationError(RuntimeError):
    """Sanitized failure safe to display to the local caller."""


async def initiate_call(
    to_number: str,
    *,
    idempotency_key: str | None = None,
    template: str | None = None,
    greeting: str | None = None,
) -> dict:
    """Run a predefined trial scenario for a verified Indian mobile.

    Reuse an idempotency key for retries. A ten-minute recipient guard also
    prevents rapid duplicate calls across backend workers without a key.
    Unknown network outcomes require reconciliation, never automatic retry.
    """
    to_number = validate_phone_number(to_number)
    if not to_number.startswith("+91") or len(to_number) != 13:
        raise ValueError("This trial flow supports Indian +91 mobile numbers only.")
    if to_number[3] not in "6789":
        raise ValueError("Enter a valid Indian mobile number in E.164 format.")
    if greeting is not None:
        raise TrialCapabilityError(
            "Custom greetings and Orbit conversations are unavailable in the "
            "documented outbound trial template flow."
        )
    if idempotency_key is not None and (
        not isinstance(idempotency_key, str)
        or not idempotency_key.strip()
        or len(idempotency_key) > 128
    ):
        raise ValueError("idempotency_key must contain 1 to 128 characters.")

    settings = TrialVoiceSettings.from_env(template=template)
    if to_number not in settings.verified_numbers:
        raise ValueError(
            "Verify this recipient in Twilio Console, then add it to "
            "TWILIO_VERIFIED_NUMBERS. Twilio also enforces verification and country limits."
        )
    # The worker owns reserve/create/save even if the awaiting handler is
    # cancelled; the synchronous SDK never blocks the ASGI event loop.
    return await asyncio.to_thread(
        _initiate_call, settings, to_number, idempotency_key or uuid4().hex
    )


def _initiate_call(settings, to_number, idempotency_key):
    def digest(value):
        return hashlib.sha256(value.encode()).hexdigest()

    request_id = digest(settings.account_sid + ":" + idempotency_key)
    recipient = digest(settings.account_sid + ":" + to_number)
    payload = digest(json.dumps([
        to_number, settings.phone_number, settings.template_url, settings.status_callback
    ]))
    store = CallStore(settings.state_db)
    cached = store.reserve(request_id, recipient, payload)
    if cached is not None:
        return {**cached, "deduplicated": True}

    kwargs = {
        "to": to_number,
        # Fixed trial caller supplied by the Console, not a recipient override.
        "from_": settings.phone_number,
        "url": settings.template_url,
    }
    if settings.status_callback:
        kwargs["status_callback"] = settings.status_callback
    try:
        client = Client(
            settings.account_sid,
            settings.auth_token,
            http_client=TwilioHttpClient(timeout=15, max_retries=0),
        )
        call = client.calls.create(**kwargs)
    except TwilioRestException as exc:
        # SDK exceptions may expose phone numbers/URLs. Log only status/code.
        rejected = 400 <= (exc.status or 0) < 500 and exc.status != 408
        store.fail(request_id, rejected=rejected)
        logger.warning("Trial call API failure status=%s code=%s", exc.status, exc.code)
        raise CallInitiationError(
            f"Twilio {'rejected the call' if rejected else 'returned an uncertain outcome'} "
            f"(HTTP {exc.status}, code {exc.code}). "
            "Check Twilio call logs and trial eligibility; no alternate URL was attempted."
        ) from None
    except Exception:
        store.fail(request_id, rejected=False)
        logger.warning("Trial call outcome unknown; automatic retry blocked")
        raise CallInitiationError(
            "Call outcome is unknown. Check Twilio call logs before retrying; "
            "this recipient is held to prevent duplicate calls."
        ) from None

    result = {
        "success": True,
        "call_sid": call.sid,
        "call_status": call.status,
        "mode": "trial_template",
        "template": settings.template,
        "conversational": False,
    }
    # A failed save leaves a pending reservation, blocking a duplicate call.
    try:
        store.accept(request_id, result)
    except Exception:
        logger.error("Call accepted but local persistence failed call_sid=%s", call.sid)
        raise CallInitiationError(
            f"Twilio accepted call {call.sid}, but saving its result failed. "
            "Do not redial; check Twilio call logs."
        ) from None
    logger.info("Trial template call accepted call_sid=%s status=%s", call.sid, call.status)
    return {**result, "deduplicated": False}


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("recipient", help="Verified Indian mobile in +91 E.164 format")
    parser.add_argument("--idempotency-key", help="Stable request ID; reuse for retries")
    parser.add_argument("--template", help="One of the four documented Voice template names")
    args = parser.parse_args()
    try:
        print(json.dumps(asyncio.run(initiate_call(
            args.recipient,
            idempotency_key=args.idempotency_key,
            template=args.template,
        )), indent=2))
    except (ValueError, RuntimeError) as error:
        parser.exit(1, f"Call not started: {error}\n")
