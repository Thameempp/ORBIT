"""Short-lived signed browser sessions for the single-owner Orbit frontend."""

import hashlib
import hmac
import os
import secrets
import time

from fastapi import HTTPException, Request

COOKIE_NAME = "orbit_session"
SESSION_SECONDS = 43200


def issue_session(secret: str, *, now=None):
    expires = int(time.time() if now is None else now) + SESSION_SECONDS
    payload = f"{expires}.{secrets.token_urlsafe(24)}"
    signature = hmac.new(secret.encode(), ("orbit-web-v1." + payload).encode(), hashlib.sha256).hexdigest()
    return payload + "." + signature, expires


def session_expiry(value: str | None, secret: str, *, now=None):
    if not value or not secret or len(value) > 256:
        return None
    try:
        expires, nonce, signature = value.split(".")
        timestamp = int(expires)
        expected = hmac.new(secret.encode(), f"orbit-web-v1.{expires}.{nonce}".encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(signature, expected) or timestamp <= (time.time() if now is None else now):
            return None
        return timestamp
    except (ValueError, TypeError):
        return None


def frontend_origins(request: Request):
    origins = {str(request.base_url).rstrip("/")}
    configured = os.getenv("ORBIT_FRONTEND_ORIGIN", "http://127.0.0.1:5173").strip().rstrip("/")
    if configured:
        origins.add(configured)
    return origins


def check_browser_write(request: Request):
    if request.method in {"GET", "HEAD", "OPTIONS"}:
        return
    if request.headers.get("x-orbit-request") != "web":
        raise HTTPException(403, "This browser action requires an Orbit request header.")
    origin = request.headers.get("origin")
    if origin and origin not in frontend_origins(request):
        raise HTTPException(403, "This browser origin is not allowed.")
