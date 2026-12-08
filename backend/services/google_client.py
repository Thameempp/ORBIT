"""Bounded async requests to the three supported Google APIs."""

import asyncio
from contextlib import asynccontextmanager
from contextvars import ContextVar
from urllib.parse import quote

import httpx

from services.google_auth import GoogleIntegrationError, GoogleSettings, load_credentials

BASES = {
    "gmail": "https://gmail.googleapis.com/gmail/v1/users/me",
    "tasks": "https://tasks.googleapis.com/tasks/v1",
    "calendar": "https://www.googleapis.com/calendar/v3",
}


def resource_id(value: str) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > 1024:
        raise ValueError("A nonempty Google resource ID is required.")
    return quote(value.strip(), safe="")


def result_limit(value: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= 20:
        raise ValueError("limit must be between 1 and 20.")
    return value


class GoogleClient:
    def __init__(self, settings: GoogleSettings | None = None):
        self.settings = settings or GoogleSettings.from_env()
        self._http = None
        self._credential_snapshot = ContextVar('orbit_google_credentials', default=None)

    @asynccontextmanager
    async def snapshot(self):
        credentials = await asyncio.to_thread(load_credentials, self.settings)
        marker = self._credential_snapshot.set(credentials)
        try:
            yield
        finally:
            self._credential_snapshot.reset(marker)

    async def open(self):
        if self._http is None:
            self._http = httpx.AsyncClient(timeout=20, follow_redirects=False)

    async def aclose(self):
        if self._http is not None:
            await self._http.aclose()
            self._http = None

    async def request(self, service: str, method: str, path: str, *, params=None, body=None, headers=None):
        credentials = self._credential_snapshot.get() or await asyncio.to_thread(load_credentials, self.settings)
        try:
            async def send(client):
                return await client.request(
                    method, BASES[service] + path, params=params, json=body,
                    headers={**(headers or {}), "Authorization": "Bearer " + credentials.token},
                )
            if self._http is not None:
                response = await send(self._http)
            else:
                async with httpx.AsyncClient(timeout=20, follow_redirects=False) as client:
                    response = await send(client)
        except httpx.RequestError:
            message = "Could not reach Google."
            if method != "GET":
                message += " The action's outcome is uncertain; check Google before retrying."
            raise GoogleIntegrationError(message) from None
        if response.status_code == 401:
            raise GoogleIntegrationError("Google sign-in expired. Open /api/v1/google/connect in Orbit to reconnect.", code='needs_sign_in')
        if response.status_code == 403:
            raise GoogleIntegrationError(f"Google denied {service} access. Enable its API, check account permissions and reauthorize the required scopes.", code='permissions')
        if response.status_code == 404:
            raise GoogleIntegrationError("The requested Google resource was not found or is inaccessible.", code='resource_unavailable')
        if response.status_code == 412:
            raise GoogleIntegrationError("The Google item changed during sync.", code='conflict')
        if response.status_code >= 400:
            raise GoogleIntegrationError(f"Google {service} returned HTTP {response.status_code}. Check the request in Google before retrying an action.")
        if response.status_code == 204:
            return {}
        try:
            return response.json()
        except ValueError:
            raise GoogleIntegrationError("Google returned an unreadable response. Check Google before retrying an action.") from None
