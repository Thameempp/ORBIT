"""Authenticated outbound-call API; dialing is performed by the voice worker."""

import asyncio
import hmac
import os
from typing import Annotated

from dotenv import load_dotenv
from fastapi import APIRouter, Depends, Header, HTTPException, Request, Query
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, ConfigDict, Field, field_validator

from config import BACKEND_DIR, validate_phone_number
from services.call_store import DuplicateCallError
from services.outbound_store import OutboundStore, session_response
from services.phone_verification import PhoneVerificationError, UnverifiedRecipientError, verification_status
from services.sip_calls import DEFAULT_GREETING, initiate_sip_call
from services.sip_config import SIPSettings
from services.web_session import COOKIE_NAME, session_expiry, check_browser_write

security = HTTPBearer(auto_error=False)


async def require_api_token(request: Request, credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(security)]):
    load_dotenv(BACKEND_DIR / ".env")
    token = os.getenv("ORBIT_API_TOKEN", "")
    if not token:
        raise HTTPException(503, "ORBIT_API_TOKEN is not configured.")
    if credentials and hmac.compare_digest(credentials.credentials, token):
        return
    if session_expiry(request.cookies.get(COOKIE_NAME), token):
        check_browser_write(request)
        return
    raise HTTPException(401, "Invalid API token.", headers={"WWW-Authenticate": "Bearer"})


router = APIRouter(prefix="/api/v1", tags=["calls"], dependencies=[Depends(require_api_token)])


class PhoneRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    phone_number: str

    @field_validator("phone_number")
    @classmethod
    def phone_is_e164(cls, value):
        return validate_phone_number(value)


class OutboundCallRequest(PhoneRequest):
    greeting: str = Field(default=DEFAULT_GREETING, min_length=1, max_length=400)


@router.post("/outbound-calls", status_code=202)
async def create_outbound_call(
    payload: OutboundCallRequest,
    idempotency_key: Annotated[str, Header(alias="Idempotency-Key", min_length=1, max_length=128)],
):
    try:
        return await initiate_sip_call(payload.phone_number, idempotency_key=idempotency_key, greeting=payload.greeting)
    except UnverifiedRecipientError as error:
        raise HTTPException(422, str(error)) from None
    except DuplicateCallError as error:
        raise HTTPException(409, str(error)) from None
    except PhoneVerificationError as error:
        raise HTTPException(503, str(error)) from None
    except ValueError as error:
        raise HTTPException(422, str(error)) from None
    except RuntimeError as error:
        raise HTTPException(502, str(error)) from None


@router.get("/outbound-calls/{session_id}")
async def outbound_call_status(session_id: str):
    try:
        settings = SIPSettings.from_env(require_trunk=False, require_caller=False)
    except ValueError as error:
        raise HTTPException(503, str(error)) from None
    store = await asyncio.to_thread(OutboundStore, settings.state_db)
    session = await asyncio.to_thread(store.session, session_id)
    if not session:
        raise HTTPException(404, "Call session not found.")
    return session_response(session)


@router.get("/outbound-calls")
async def outbound_calls(limit: Annotated[int, Query(ge=1, le=100)] = 20,
                         offset: Annotated[int, Query(ge=0)] = 0):
    try:
        settings = SIPSettings.from_env(require_trunk=False, require_caller=False)
        store = await asyncio.to_thread(OutboundStore, settings.state_db)
        return await asyncio.to_thread(store.list_sessions, limit=limit, offset=offset)
    except ValueError as error:
        raise HTTPException(503, str(error)) from None


@router.post("/phone-verifications/status")
async def phone_verification_status(payload: PhoneRequest):
    try:
        settings = SIPSettings.from_env(require_trunk=False, require_caller=False)
        return await verification_status(payload.phone_number, trial_mode=settings.trial_mode)
    except PhoneVerificationError as error:
        raise HTTPException(503, str(error)) from None
    except ValueError as error:
        raise HTTPException(503, str(error)) from None
