"""Google web-server OAuth with expiring browser-bound state and PKCE."""

import hashlib
import hmac
import json
import os
import secrets
import time
from urllib.parse import urlsplit

from google_auth_oauthlib.flow import Flow

from database import Database, database_path
from services.google_auth import SCOPES, GoogleIntegrationError, GoogleSettings, save_credentials

CALLBACK_PATH = "/api/v1/google/oauth/callback"
CONNECT_PATH = "/api/v1/google/connect"
STATE_TTL = 600


def redirect_uri():
    GoogleSettings.from_env()  # Load Orbit's environment before reading the URI.
    value = os.getenv("GOOGLE_OAUTH_REDIRECT_URI", "http://127.0.0.1:8001" + CALLBACK_PATH).strip()
    parts = urlsplit(value)
    try:
        valid_port = parts.port != 0
    except ValueError:
        valid_port = False
    if (not valid_port or not parts.hostname or parts.username or parts.password or parts.query or parts.fragment
            or parts.path != CALLBACK_PATH or any(c.isspace() for c in value)
            or not (parts.scheme == "https" or (parts.scheme == "http" and parts.hostname in {"localhost", "127.0.0.1", "::1"}))):
        raise GoogleIntegrationError("GOOGLE_OAUTH_REDIRECT_URI must be an HTTPS callback URL (HTTP is allowed on localhost), ending in " + CALLBACK_PATH)
    return value


def connect_url():
    parts = urlsplit(redirect_uri())
    return f"{parts.scheme}://{parts.netloc}" + CONNECT_PATH


class OAuthStateStore(Database):
    def __init__(self, path=None):
        super().__init__(path or database_path())
        with self.connection() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS google_oauth_sessions (
                state_hash TEXT PRIMARY KEY, browser_hash TEXT NOT NULL,
                verifier TEXT NOT NULL, redirect_uri TEXT NOT NULL,
                client_id TEXT NOT NULL, expires REAL NOT NULL
            )""")
        os.chmod(self.path, 0o600)

    @staticmethod
    def digest(value):
        return hashlib.sha256(value.encode()).hexdigest()

    def create(self, state, browser, verifier, uri, client_id, now):
        with self.connection() as db:
            db.execute("DELETE FROM google_oauth_sessions WHERE expires<=?", (now,))
            db.execute("INSERT INTO google_oauth_sessions VALUES (?,?,?,?,?,?)",
                       (self.digest(state), self.digest(browser), verifier, uri, client_id, now + STATE_TTL))

    def consume(self, state, browser, now):
        with self.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT * FROM google_oauth_sessions WHERE state_hash=?", (self.digest(state),)).fetchone()
            if not row or row["expires"] <= now or not hmac.compare_digest(row["browser_hash"], self.digest(browser)):
                return None
            db.execute("DELETE FROM google_oauth_sessions WHERE state_hash=?", (row["state_hash"],))
        return dict(row)


class GoogleWebOAuth:
    def __init__(self, settings=None, store=None):
        self.settings = settings or GoogleSettings.from_env()
        self.store = store or OAuthStateStore()

    def config(self):
        try:
            config = json.loads(self.settings.client_file.read_text())
        except (OSError, ValueError):
            raise GoogleIntegrationError("Save your Google Web application OAuth client JSON to " + str(self.settings.client_file) + ". See GOOGLE_SETUP.md.") from None
        web = config.get("web", {}) if isinstance(config, dict) else {}
        if not isinstance(web, dict):
            web = {}
        if not all(web.get(key) for key in ("client_id", "client_secret", "auth_uri", "token_uri")):
            raise GoogleIntegrationError("Create a Web application OAuth client in Google Cloud and download its JSON. Desktop clients are not accepted.")
        uri = redirect_uri()
        if uri not in web.get("redirect_uris", []):
            raise GoogleIntegrationError("Add " + uri + " to the Web client's Authorized redirect URIs, then download its updated JSON.")
        return config, uri

    def begin(self, *, now=None):
        config, uri = self.config()
        browser, state = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
        flow = Flow.from_client_config(config, scopes=list(SCOPES), redirect_uri=uri, autogenerate_code_verifier=True)
        url, state = flow.authorization_url(access_type="offline", include_granted_scopes="true", prompt="consent", state=state)
        self.store.create(state, browser, flow.code_verifier, uri, config["web"]["client_id"], time.time() if now is None else now)
        return {"authorization_url": url, "browser_token": browser, "redirect_uri": uri}

    def finish(self, *, state, browser, code=None, error=None, now=None):
        if not state or not browser:
            raise GoogleIntegrationError("Google sign-in state is missing. Start again from Orbit's Connect Google page using the same browser and hostname.")
        saved = self.store.consume(state, browser, time.time() if now is None else now)
        if not saved:
            raise GoogleIntegrationError("Google sign-in expired, was already used or belongs to another browser. Connect Google again.")
        if error or not code:
            raise GoogleIntegrationError("Google authorization was canceled or declined. Connect again and grant the requested permissions.")
        config, uri = self.config()
        if uri != saved["redirect_uri"] or config["web"]["client_id"] != saved["client_id"]:
            raise GoogleIntegrationError("Google OAuth settings changed during sign-in. Connect Google again.")
        try:
            flow = Flow.from_client_config(config, scopes=list(SCOPES), redirect_uri=uri,
                                           state=state, code_verifier=saved["verifier"], autogenerate_code_verifier=False)
            flow.fetch_token(code=code, timeout=20)
            credentials = flow.credentials
            granted = credentials.granted_scopes
            if (granted is not None and not set(SCOPES).issubset(granted)) or not credentials.has_scopes(SCOPES):
                raise GoogleIntegrationError("Grant all requested Gmail, Tasks and Calendar permissions, then reconnect.")
            if not credentials.refresh_token:
                raise GoogleIntegrationError("Google did not grant offline access. Revoke the old Orbit grant in Google account settings and reconnect.")
            save_credentials(credentials, self.settings.token_file)
        except GoogleIntegrationError:
            raise
        except Exception:
            raise GoogleIntegrationError("Google authorization could not finish. Check the Web client, callback URL and test-user account, then connect again.") from None
