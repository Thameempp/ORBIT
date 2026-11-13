"""Read-only recipient checks against the selected SIP carrier."""

import asyncio
import logging
import os

from twilio.http.http_client import TwilioHttpClient
from twilio.rest import Client

from config import validate_phone_number

logger = logging.getLogger("orbit.verification")


class PhoneVerificationError(RuntimeError):
    pass


class UnverifiedRecipientError(ValueError):
    pass


def _check(number: str, trial_mode: bool) -> dict:
    sid = os.getenv("TWILIO_ACCOUNT_SID", "").strip()
    token = os.getenv("TWILIO_AUTH_TOKEN", "").strip()
    if not sid or not token:
        raise PhoneVerificationError("Twilio credentials are required for recipient verification.")
    try:
        client = Client(sid, token, http_client=TwilioHttpClient(timeout=10, max_retries=0))
        account = client.api.accounts(sid).fetch()
        if account.status != "active":
            raise PhoneVerificationError("The configured Twilio account is not active.")
        # A local flag never overrides a live Trial entitlement.
        required = trial_mode or account.type.lower() == "trial"
        verified = bool(client.outgoing_caller_ids.list(phone_number=number, limit=1)) if required else True
        return {"verified": verified, "verification_required": required, "account_type": account.type}
    except PhoneVerificationError:
        raise
    except Exception as error:
        logger.warning("Twilio verification check failed code=%s", getattr(error, "code", None))
        raise PhoneVerificationError("Twilio could not confirm recipient verification. No call was dispatched.") from None


async def verification_status(number: str, *, trial_mode=True) -> dict:
    number = validate_phone_number(number)
    provider = os.getenv("SIP_PROVIDER", "twilio").strip().lower()
    if provider != "twilio":
        raise PhoneVerificationError("Recipient verification is not configured for the selected SIP carrier.")
    return await asyncio.to_thread(_check, number, trial_mode)


async def require_verified_recipient(number: str, *, trial_mode=True) -> dict:
    result = await verification_status(number, trial_mode=trial_mode)
    if not result["verified"]:
        raise UnverifiedRecipientError(
            "Verify this destination in the configured Twilio account, "
            "then retry. No call was dispatched."
        )
    return result
