"""Single-owner GitHub App web authorization; encrypted, backend-only credentials."""

import base64
import hashlib
import hmac
import json
import os
import re
import secrets
import sqlite3
import tempfile
import time
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlencode, urlsplit

import httpx
from cryptography.fernet import Fernet, InvalidToken
from dotenv import load_dotenv

from config import BACKEND_DIR
from database import Database

CALLBACK_PATH = '/api/v1/github/oauth/callback'
STATE_TTL = 600
TOKEN_URL = 'https://github.com/login/oauth/access_token'


class GitHubError(RuntimeError):
    def __init__(self, message, *, code='unavailable'):
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class GitHubSettings:
    client_id: str = ''
    client_secret: str = field(default='', repr=False)
    redirect_uri: str = 'http://127.0.0.1:8001' + CALLBACK_PATH
    app_slug: str = ''
    db_path: Path = BACKEND_DIR / 'var/github/connection.sqlite3'

    @classmethod
    def from_env(cls):
        load_dotenv(BACKEND_DIR / '.env')
        path = Path(os.getenv('GITHUB_STATE_DB') or 'var/github/connection.sqlite3').expanduser()
        result = cls(os.getenv('GITHUB_CLIENT_ID', '').strip(), os.getenv('GITHUB_CLIENT_SECRET', '').strip(),
                     os.getenv('GITHUB_OAUTH_REDIRECT_URI', cls.redirect_uri).strip(),
                     os.getenv('GITHUB_APP_SLUG', '').strip(), path if path.is_absolute() else BACKEND_DIR / path)
        try:
            parts = urlsplit(result.redirect_uri)
            valid = parts.port != 0
        except ValueError:
            raise GitHubError('Invalid GITHUB_OAUTH_REDIRECT_URI.', code='needs_setup') from None
        if (not valid or not parts.hostname or parts.username or parts.password or parts.query or parts.fragment
                or parts.path != CALLBACK_PATH or any(c.isspace() for c in result.redirect_uri)
                or not (parts.scheme == 'https' or parts.scheme == 'http' and parts.hostname in {'localhost', '127.0.0.1', '::1'})):
            raise GitHubError('GITHUB_OAUTH_REDIRECT_URI must use HTTPS (or localhost HTTP) and end in ' + CALLBACK_PATH, code='needs_setup')
        if result.app_slug and not re.fullmatch(r'[a-zA-Z0-9-]{1,100}', result.app_slug):
            raise GitHubError('GITHUB_APP_SLUG must be the GitHub App URL slug.', code='needs_setup')
        return result

    @property
    def configured(self):
        return bool(self.client_id and self.client_secret)

    @property
    def installation_url(self):
        return f'https://github.com/apps/{self.app_slug}/installations/new' if self.app_slug else ''

    def require_configured(self):
        if not self.configured:
            raise GitHubError('Add GITHUB_CLIENT_ID and GITHUB_CLIENT_SECRET for a GitHub App to backend/.env. See GITHUB_SETUP.md.', code='needs_setup')


def token_request(settings, data, transport=None):
    try:
        with httpx.Client(timeout=15, follow_redirects=False, transport=transport) as client:
            response = client.post(TOKEN_URL, headers={'Accept': 'application/json'},
                                   data={'client_id': settings.client_id, 'client_secret': settings.client_secret, **data})
        payload = response.json()
        if response.status_code != 200 or not isinstance(payload, dict) or payload.get('error') or not str(payload.get('access_token', '')).startswith('ghu_'):
            raise GitHubError('GitHub App authorization failed or expired. Connect GitHub again.',
                              code='unavailable' if response.status_code >= 500 or response.status_code == 429 else 'needs_sign_in')
        now = time.time()
        return {**payload, 'expires_at': now + int(payload['expires_in']) if payload.get('expires_in') else None,
                'refresh_expires_at': now + int(payload['refresh_token_expires_in']) if payload.get('refresh_token_expires_in') else None,
                'client_id': settings.client_id}
    except GitHubError:
        raise
    except (httpx.HTTPError, ValueError, TypeError):
        raise GitHubError('GitHub authorization could not be completed. Try connecting again.') from None


class GitHubStore(Database):
    @contextmanager
    def connection(self):
        try:
            with super().connection() as db:
                # Allow a second process to wait for a slow rotating-token refresh.
                db.execute('PRAGMA busy_timeout=30000')
                yield db
        except sqlite3.Error:
            raise GitHubError('GitHub connection storage is unavailable. Try again or check the configured state database.') from None

    def __init__(self, path):
        super().__init__(path)
        self.path.parent.chmod(0o700)
        key_path = self.path.with_suffix('.key')
        if not key_path.exists():
            fd, temporary = tempfile.mkstemp(dir=self.path.parent)
            try:
                with os.fdopen(fd, 'wb') as stream:
                    os.fchmod(stream.fileno(), 0o600)
                    stream.write(Fernet.generate_key())
                try:
                    os.link(temporary, key_path)  # Atomic, never overwrite another process's key.
                except FileExistsError:
                    pass
            finally:
                os.unlink(temporary)
        try:
            self.cipher = Fernet(key_path.read_bytes())
        except (ValueError, OSError):
            raise GitHubError('GitHub credential encryption key is unavailable. Restore it or reconnect using a fresh GitHub state database.') from None
        key_path.chmod(0o600)
        with self.connection() as db:
            db.executescript('''CREATE TABLE IF NOT EXISTS github_credentials (id INTEGER PRIMARY KEY CHECK(id=1), secret BLOB NOT NULL);
                CREATE TABLE IF NOT EXISTS github_oauth_state (digest TEXT PRIMARY KEY, browser TEXT NOT NULL, secret BLOB NOT NULL, expires REAL NOT NULL);''')
        self.path.chmod(0o600)

    def seal(self, value):
        return self.cipher.encrypt(json.dumps(value).encode())

    def open(self, value):
        try:
            return json.loads(self.cipher.decrypt(value))
        except (InvalidToken, ValueError):
            raise GitHubError('GitHub credentials could not be decrypted. Reconnect GitHub.', code='needs_sign_in') from None

    def credentials(self):
        with self.connection() as db:
            row = db.execute('SELECT secret FROM github_credentials WHERE id=1').fetchone()
        return self.open(row['secret']) if row else None

    def save(self, value):
        with self.connection() as db:
            db.execute('INSERT OR REPLACE INTO github_credentials VALUES (1,?)', (self.seal(value),))

    def disconnect(self):
        with self.connection() as db:
            db.execute('BEGIN IMMEDIATE')
            db.execute('DELETE FROM github_credentials')
            db.execute('DELETE FROM github_oauth_state')

    def access_token(self, settings, transport=None, *, force_refresh=False):
        settings.require_configured()
        # A rotating refresh token may be consumed only once across API/worker processes.
        with self.connection() as db:
            db.execute('BEGIN IMMEDIATE')
            row = db.execute('SELECT secret FROM github_credentials WHERE id=1').fetchone()
            if not row:
                raise GitHubError('GitHub is not connected. Open Connections and connect GitHub.', code='needs_sign_in')
            value = self.open(row['secret'])
            if value.get('client_id') != settings.client_id:
                raise GitHubError('The GitHub App changed. Reconnect GitHub.', code='needs_sign_in')
            if (value.get('expires_at') and value['expires_at'] <= time.time() + 60
                    or force_refresh and value.get('refresh_token')):
                if not value.get('refresh_token') or (value.get('refresh_expires_at') or 0) <= time.time():
                    raise GitHubError('GitHub sign-in expired. Reconnect GitHub.', code='needs_sign_in')
                refreshed = token_request(settings, {'grant_type': 'refresh_token', 'refresh_token': value['refresh_token']}, transport)
                value = {**value, **refreshed}
                db.execute('UPDATE github_credentials SET secret=? WHERE id=1', (self.seal(value),))
            return value['access_token']


class GitHubOAuth:
    def __init__(self, settings=None, store=None, transport=None):
        self.settings = settings or GitHubSettings.from_env()
        self.store = store or GitHubStore(self.settings.db_path)
        self.transport = transport

    @staticmethod
    def digest(value):
        return hashlib.sha256(value.encode()).hexdigest()

    def begin(self):
        self.settings.require_configured()
        state, browser, verifier = (secrets.token_urlsafe(32) for _ in range(3))
        saved = {'verifier': verifier, 'client_id': self.settings.client_id, 'redirect_uri': self.settings.redirect_uri}
        with self.store.connection() as db:
            db.execute('DELETE FROM github_oauth_state WHERE expires<=?', (time.time(),))
            db.execute('INSERT INTO github_oauth_state VALUES (?,?,?,?)',
                       (self.digest(state), self.digest(browser), self.store.seal(saved), time.time() + STATE_TTL))
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip('=')
        return {'authorization_url': 'https://github.com/login/oauth/authorize?' + urlencode({
                    'client_id': self.settings.client_id, 'redirect_uri': self.settings.redirect_uri,
                    'state': state, 'scope': 'offline_access', 'code_challenge': challenge, 'code_challenge_method': 'S256'}),
                'browser_token': browser, 'redirect_uri': self.settings.redirect_uri}

    def finish(self, *, state, browser, code=None, error=None):
        if not state or not browser or len(state) > 256 or len(browser) > 256:
            raise GitHubError('GitHub sign-in state is missing. Start again using the same browser and hostname.')
        with self.store.connection() as db:
            db.execute('BEGIN IMMEDIATE')
            row = db.execute('SELECT * FROM github_oauth_state WHERE digest=?', (self.digest(state),)).fetchone()
            if not row or row['expires'] <= time.time() or not hmac.compare_digest(row['browser'], self.digest(browser)):
                raise GitHubError('GitHub sign-in expired, was already used, or belongs to another browser. Connect again.')
            saved = self.store.open(row['secret'])
            db.execute('DELETE FROM github_oauth_state WHERE digest=?', (self.digest(state),))
        if error or not code or len(code) > 512:
            raise GitHubError('GitHub authorization was canceled. Connect again when ready.')
        if saved['client_id'] != self.settings.client_id or saved['redirect_uri'] != self.settings.redirect_uri:
            raise GitHubError('GitHub settings changed during sign-in. Connect again.')
        token = token_request(self.settings, {'code': code, 'redirect_uri': saved['redirect_uri'], 'code_verifier': saved['verifier']}, self.transport)
        try:
            with httpx.Client(timeout=15, follow_redirects=False, transport=self.transport) as client:
                response = client.get('https://api.github.com/user', headers={'Authorization': 'Bearer ' + token['access_token'], 'Accept': 'application/vnd.github+json'})
            response.raise_for_status()
            user = response.json()
            if not isinstance(user, dict) or not isinstance(user.get('login'), str):
                raise ValueError()
        except (httpx.HTTPError, ValueError):
            raise GitHubError('GitHub account could not be verified. Connect again.') from None
        self.store.save({**token, 'login': user['login']})
