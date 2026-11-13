"""Lazy, validated settings for the template-only Twilio trial flow."""

import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit

from dotenv import load_dotenv

BACKEND_DIR = Path(__file__).resolve().parent
TEMPLATES = frozenset({
    "voice_speech_recognition", "voice_text_to_speech",
    "voice_keyboard_input", "voice_play_audio",
})


def validate_phone_number(value: str) -> str:
    if not isinstance(value, str) or not re.fullmatch(r"\+[1-9][0-9]{7,14}", value.strip()):
        raise ValueError("Phone number must be E.164, beginning with + and a country code.")
    return value.strip()


@dataclass(frozen=True)
class TrialVoiceSettings:
    account_sid: str
    auth_token: str = field(repr=False)
    phone_number: str
    verified_numbers: frozenset[str]
    template: str
    public_base_url: str
    state_db: Path

    @property
    def template_url(self) -> str:
        return f"https://webhooks.twilio.com/v1/Voice/Template/{self.template}"

    @property
    def status_callback(self) -> str | None:
        if self.public_base_url:
            return self.public_base_url + "/api/voice/twilio/status"
        return None

    @classmethod
    def from_env(cls, *, template: str | None = None):
        load_dotenv(BACKEND_DIR / ".env")
        required = ("TWILIO_ACCOUNT_SID", "TWILIO_AUTH_TOKEN", "TWILIO_PHONE_NUMBER")
        missing = [name for name in required if not os.getenv(name, "").strip()]
        if missing:
            raise ValueError("Missing environment variables: " + ", ".join(missing))
        selected = template if template is not None else os.getenv(
            "TWILIO_TRIAL_TEMPLATE", "voice_text_to_speech"
        )
        if not isinstance(selected, str) or selected not in TEMPLATES:
            raise ValueError("Choose a documented TWILIO_TRIAL_TEMPLATE: " + ", ".join(sorted(TEMPLATES)))
        base_url = os.getenv("TWILIO_PUBLIC_BASE_URL", "").strip().rstrip("/")
        if base_url:
            parts = urlsplit(base_url)
            # Accessing .port also rejects malformed/non-numeric ports.
            port = parts.port
            if (
                parts.scheme != "https" or not parts.hostname or parts.username
                or parts.password or parts.query or parts.fragment or parts.path
                or any(character.isspace() for character in base_url) or port == 0
            ):
                raise ValueError("TWILIO_PUBLIC_BASE_URL must be an HTTPS origin without a path or credentials.")
        state_db = Path(os.getenv("TWILIO_CALL_STATE_DB") or "var/twilio_calls.sqlite3")
        if not state_db.is_absolute():
            state_db = BACKEND_DIR / state_db
        return cls(
            account_sid=os.environ["TWILIO_ACCOUNT_SID"].strip(),
            auth_token=os.environ["TWILIO_AUTH_TOKEN"].strip(),
            phone_number=validate_phone_number(os.environ["TWILIO_PHONE_NUMBER"]),
            verified_numbers=frozenset(
                validate_phone_number(number)
                for number in os.getenv("TWILIO_VERIFIED_NUMBERS", "").split(",")
                if number.strip()
            ),
            template=selected,
            public_base_url=base_url,
            state_db=state_db,
        )
