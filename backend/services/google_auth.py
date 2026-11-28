"""Single-owner Google OAuth credentials, shared by the API and voice worker."""

import json
import os
import tempfile
import threading
from dataclasses import dataclass
from functools import partial
from pathlib import Path
from zoneinfo import ZoneInfo

from dotenv import load_dotenv
from google.auth.exceptions import GoogleAuthError, TransportError
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials

from config import BACKEND_DIR, validate_phone_number

SCOPES = (
    "https://www.googleapis.com/auth/gmail.readonly",
    "https://www.googleapis.com/auth/gmail.compose",
    "https://www.googleapis.com/auth/tasks",
    "https://www.googleapis.com/auth/calendar.events.owned",
)
_refresh_lock = threading.Lock()


class GoogleIntegrationError(RuntimeError):
    def __init__(self, message, *, code='unavailable'):
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class GoogleSettings:
    client_file: Path
    token_file: Path
    calendar_id: str
    task_list_id: str
    timezone: str
    owner_phone: str

    @classmethod
    def from_env(cls):
        load_dotenv(BACKEND_DIR / ".env")

        def path(key, default):
            value = Path(os.getenv(key) or default).expanduser()
            return value if value.is_absolute() else BACKEND_DIR / value

        timezone = os.getenv("GOOGLE_TIMEZONE") or "Asia/Kolkata"
        try:
            ZoneInfo(timezone)
        except (KeyError, ValueError):
            raise GoogleIntegrationError("GOOGLE_TIMEZONE must be a valid IANA time zone.", code='needs_setup') from None
        owner = os.getenv("GOOGLE_OWNER_PHONE_NUMBER", "").strip()
        return cls(
            client_file=path("GOOGLE_OAUTH_CLIENT_FILE", "var/google/oauth-client.json"),
            token_file=path("GOOGLE_OAUTH_TOKEN_FILE", "var/google/token.json"),
            calendar_id=os.getenv("GOOGLE_CALENDAR_ID") or "primary",
            task_list_id=os.getenv("GOOGLE_TASK_LIST_ID") or "@default",
            timezone=timezone,
            owner_phone=validate_phone_number(owner) if owner else "",
        )


def save_credentials(credentials: Credentials, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd, temporary = tempfile.mkstemp(prefix=".token-", dir=path.parent)
    try:
        with os.fdopen(fd, "w") as stream:
            os.fchmod(stream.fileno(), 0o600)
            stream.write(credentials.to_json())
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def load_credentials(settings: GoogleSettings, *, force_refresh=False) -> Credentials:
    with _refresh_lock:
        try:
            # Preserve the granted scopes in the file rather than assuming them.
            credentials = Credentials.from_authorized_user_file(str(settings.token_file))
            if not credentials.has_scopes(SCOPES):
                raise GoogleIntegrationError("Google permissions changed. Open /api/v1/google/connect in Orbit to reconnect.", code='needs_sign_in')
            if not credentials.valid or force_refresh and credentials.refresh_token:
                if not credentials.refresh_token:
                    raise GoogleIntegrationError("Google sign-in is required. Open /api/v1/google/connect in Orbit to sign in.", code='needs_sign_in')
                credentials.refresh(partial(Request(), timeout=15))
                save_credentials(credentials, settings.token_file)
            return credentials
        except GoogleIntegrationError:
            raise
        except FileNotFoundError:
            raise GoogleIntegrationError("Google is not connected. Follow GOOGLE_SETUP.md, open /api/v1/google/connect in Orbit to sign in.", code='needs_sign_in') from None
        except TransportError:
            raise GoogleIntegrationError("Could not reach Google to refresh credentials.", code='unavailable') from None
        except GoogleAuthError as error:
            if getattr(error, 'retryable', False):
                raise GoogleIntegrationError("Google credential refresh is temporarily unavailable.", code='unavailable') from None
            raise GoogleIntegrationError("Google credentials could not be loaded or refreshed. Open /api/v1/google/connect in Orbit to reconnect.", code='needs_sign_in') from None
        except OSError:
            raise GoogleIntegrationError("Google credential storage is unavailable. Check file permissions and the configured token path.", code='needs_setup') from None
        except (ValueError, json.JSONDecodeError):
            raise GoogleIntegrationError("Google credentials could not be loaded or refreshed. Open /api/v1/google/connect in Orbit to reconnect.", code='needs_sign_in') from None
