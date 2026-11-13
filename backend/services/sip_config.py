"""Settings shared by SIP trunk setup and outbound calls."""

import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit

from dotenv import load_dotenv

from config import BACKEND_DIR, validate_phone_number


@dataclass(frozen=True)
class SIPSettings:
    url: str
    api_key: str = field(repr=False)
    api_secret: str = field(repr=False)
    caller: str
    trunk_id: str
    agent_name: str
    verified_numbers: frozenset[str]
    state_db: Path
    ringing_seconds: int
    max_call_seconds: int
    trial_mode: bool
    provider: str
    destination_country: str

    @classmethod
    def from_env(cls, *, require_trunk=True, require_caller=True):
        load_dotenv(BACKEND_DIR / ".env")
        provider = os.getenv("SIP_PROVIDER", "twilio").strip().lower()
        if not provider:
            raise ValueError("No SIP carrier is configured. Complete carrier setup before placing calls.")
        if provider != "twilio":
            raise ValueError("This SIP carrier integration is not configured. The existing supported carrier is twilio.")
        prefix = provider.upper()
        caller_key = prefix + "_PHONE_NUMBER"
        required = ["LIVEKIT_URL", "LIVEKIT_API_KEY", "LIVEKIT_API_SECRET"]
        if require_caller:
            required.append(caller_key)
        canonical_trunk = os.getenv("SIP_OUTBOUND_TRUNK_ID", "").strip()
        legacy_trunk = os.getenv("LIVEKIT_SIP_OUTBOUND_TRUNK_ID", "").strip()
        if canonical_trunk and legacy_trunk and canonical_trunk != legacy_trunk:
            raise ValueError("SIP_OUTBOUND_TRUNK_ID and LIVEKIT_SIP_OUTBOUND_TRUNK_ID disagree.")
        if require_trunk and not (canonical_trunk or legacy_trunk):
            raise ValueError("Set SIP_OUTBOUND_TRUNK_ID to Orbit's LiveKit outbound ST_ trunk ID.")
        missing = [name for name in required if not os.getenv(name, "").strip()]
        if missing:
            raise ValueError("Missing SIP settings: " + ", ".join(missing))
        url = os.environ["LIVEKIT_URL"].strip().rstrip("/")
        parts = urlsplit(url)
        if parts.scheme not in {"https", "wss"} or not parts.hostname or parts.username or parts.password:
            raise ValueError("LIVEKIT_URL must be an HTTPS or WSS project URL.")
        trunk_id = canonical_trunk or legacy_trunk
        if trunk_id and not re.fullmatch(r"ST_[A-Za-z0-9]+", trunk_id):
            raise ValueError("Use the LiveKit ST_ trunk ID, not the carrier's trunk ID.")
        agent_name = os.getenv("LIVEKIT_AGENT_NAME", "orbit-agent").strip()
        if not agent_name:
            raise ValueError("LIVEKIT_AGENT_NAME cannot be empty.")
        trial_key = prefix + "_TRIAL_MODE"
        trial_flag = os.getenv(trial_key, "true").strip().lower()
        if trial_flag not in {"true", "false"}:
            raise ValueError(trial_key + " must be true or false.")
        destination_country = os.getenv("SIP_DESTINATION_COUNTRY", "").strip().lower()
        if destination_country and not re.fullmatch(r"[a-z]{2}", destination_country):
            raise ValueError("SIP_DESTINATION_COUNTRY must be an ISO two-letter country code.")
        try:
            ringing = int(os.getenv("LIVEKIT_SIP_RINGING_SECONDS", "45"))
            duration = int(os.getenv("LIVEKIT_SIP_MAX_CALL_SECONDS", "600"))
        except ValueError:
            raise ValueError("SIP ringing and call limits must be integer seconds.") from None
        if not 5 <= ringing <= 80 or not 30 <= duration <= 600:
            raise ValueError("SIP ringing must be 5–80 seconds and call duration 30–600 seconds.")
        path = Path(os.getenv("SIP_CALL_STATE_DB") or os.getenv("TWILIO_CALL_STATE_DB") or "var/twilio_calls.sqlite3")
        return cls(
            url=url,
            api_key=os.environ["LIVEKIT_API_KEY"].strip(),
            api_secret=os.environ["LIVEKIT_API_SECRET"].strip(),
            caller=validate_phone_number(os.environ[caller_key]) if os.getenv(caller_key, "").strip() else "",
            trunk_id=trunk_id,
            agent_name=agent_name,
            verified_numbers=frozenset(
                validate_phone_number(number)
                for number in os.getenv(prefix + "_VERIFIED_NUMBERS", "").split(",") if number.strip()
            ),
            state_db=path if path.is_absolute() else BACKEND_DIR / path,
            ringing_seconds=ringing,
            max_call_seconds=duration,
            trial_mode=trial_flag == "true",
            provider=provider,
            destination_country=destination_country,
        )
