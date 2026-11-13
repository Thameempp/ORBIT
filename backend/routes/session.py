"""Frontend login/logout. Google OAuth credentials never enter the browser."""

import hmac
import os

from dotenv import load_dotenv
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from config import BACKEND_DIR
from routes.calls import require_api_token
from services.web_session import COOKIE_NAME, SESSION_SECONDS, issue_session, session_expiry

router = APIRouter(prefix="/api/v1/session", tags=["Workspace session"])


class LoginInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    token: str = Field(min_length=1, max_length=4096)


@router.get("")
async def status(request: Request):
    load_dotenv(BACKEND_DIR / ".env")
    expires = session_expiry(request.cookies.get(COOKIE_NAME), os.getenv("ORBIT_API_TOKEN", ""))
    return JSONResponse({"authenticated": expires is not None, "expires_at": expires}, headers={"Cache-Control": "no-store"})


@router.post("")
async def login(payload: LoginInput, request: Request):
    load_dotenv(BACKEND_DIR / ".env")
    secret = os.getenv("ORBIT_API_TOKEN", "")
    if not secret:
        raise HTTPException(503, "Orbit's workspace access token is not configured.")
    if not hmac.compare_digest(payload.token, secret):
        raise HTTPException(401, "That access token is not valid. Check ORBIT_API_TOKEN in backend/.env.")
    value, expires = issue_session(secret)
    response = JSONResponse({"authenticated": True, "expires_at": expires}, headers={"Cache-Control": "no-store"})
    response.set_cookie(COOKIE_NAME, value, max_age=SESSION_SECONDS, httponly=True,
                        secure=request.url.scheme == "https", samesite="strict", path="/")
    return response


@router.delete("", dependencies=[Depends(require_api_token)])
async def logout():
    response = JSONResponse({"authenticated": False}, headers={"Cache-Control": "no-store"})
    response.delete_cookie(COOKIE_NAME, path="/", httponly=True, samesite="strict")
    return response
