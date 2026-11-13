"""Web Google connection page, authenticated start and browser-bound callback."""

import asyncio
import html
import secrets
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse

from routes.calls import require_api_token
from services.google_auth import GoogleIntegrationError
from services.google_oauth import GoogleWebOAuth, STATE_TTL
from services.web_session import frontend_origins

router = APIRouter(prefix="/api/v1/google", tags=["Google OAuth"])
COOKIE = "orbit_google_oauth"
COOKIE_PATH = "/api/v1/google/oauth"
PRIVATE_HEADERS = {"Cache-Control": "no-store", "Referrer-Policy": "no-referrer", "X-Content-Type-Options": "nosniff"}

PAGE = """<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>Connect Google · Orbit</title><style nonce="__NONCE__">
body{font-family:system-ui;max-width:520px;margin:10vh auto;padding:24px;background:#101828;color:#f3f4f6}
input,button{box-sizing:border-box;width:100%;padding:12px;margin:10px 0;border-radius:8px;border:1px solid #667085}
button{background:#98a2ff;color:#101828;font-weight:600;cursor:pointer}#status{white-space:pre-wrap}
</style><h1>Connect Google</h1><p>Connect your Gmail, Google Tasks and Calendar to Orbit.</p>
<form id="connect"><label for="token">Orbit API token</label>
<input id="token" type="password" required autocomplete="off" placeholder="ORBIT_API_TOKEN from backend/.env">
<button id="button" type="submit">Continue with Google</button></form><p id="status" role="status"></p>
<script nonce="__NONCE__">
document.getElementById('connect').addEventListener('submit',async event=>{
event.preventDefault();const button=document.getElementById('button');const status=document.getElementById('status');
button.disabled=true;status.textContent='Opening Google sign-in…';
try{const response=await fetch('/api/v1/google/oauth/start',{method:'POST',headers:{Authorization:'Bearer '+document.getElementById('token').value.trim()}});
const data=await response.json();if(!response.ok)throw new Error(data.detail||'Connection failed.');
document.getElementById('token').value='';window.location.assign(data.authorization_url);
}catch(error){status.textContent=error.message;button.disabled=false;}});
</script></html>"""


@router.get("/connect", response_class=HTMLResponse, include_in_schema=False)
async def connect_page():
    nonce = secrets.token_urlsafe(20)
    return HTMLResponse(PAGE.replace("__NONCE__", nonce), headers={**PRIVATE_HEADERS,
        "Content-Security-Policy": f"default-src 'none'; script-src 'nonce-{nonce}'; style-src 'nonce-{nonce}'; connect-src 'self'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'"})


@router.post("/oauth/start", dependencies=[Depends(require_api_token)])
async def start(request: Request):
    try:
        result = await asyncio.to_thread(lambda: GoogleWebOAuth().begin())
    except GoogleIntegrationError as error:
        raise HTTPException(503, str(error)) from None
    uri = urlsplit(result["redirect_uri"])
    origin = request.headers.get("origin")
    if origin and origin not in {f"{uri.scheme}://{uri.netloc}", *frontend_origins(request)}:
        raise HTTPException(400, "Open Connect Google using the same origin as GOOGLE_OAUTH_REDIRECT_URI.")
    response = JSONResponse({"authorization_url": result["authorization_url"]}, headers=PRIVATE_HEADERS)
    response.set_cookie(COOKIE, result["browser_token"], max_age=STATE_TTL, httponly=True,
                        secure=uri.scheme == "https", samesite="lax", path=COOKIE_PATH)
    return response


@router.get("/oauth/callback", response_class=HTMLResponse, include_in_schema=False)
async def callback(request: Request):
    params = request.query_params
    try:
        if any(len(params.getlist(key)) > 1 for key in ("state", "code", "error")):
            raise GoogleIntegrationError("Google returned ambiguous sign-in parameters. Start again from Connect Google.")
        await asyncio.to_thread(lambda: GoogleWebOAuth().finish(
            state=params.get("state"), browser=request.cookies.get(COOKIE), code=params.get("code"), error=params.get("error"),
        ))
        message, status = "Google connected. You can return to Orbit. Automatic Google monitoring will use this connection.", 200
    except GoogleIntegrationError as error:
        message, status = str(error), 400
    response = HTMLResponse("<!doctype html><title>Orbit Google connection</title><p>" + html.escape(message) + "</p><a href='/'>Return to Orbit</a> · <a href='/api/v1/google/connect'>Connect Google</a>",
                            status_code=status, headers={**PRIVATE_HEADERS, "Content-Security-Policy": "default-src 'none'; frame-ancestors 'none'; base-uri 'none'"})
    response.delete_cookie(COOKIE, path=COOKIE_PATH, httponly=True, samesite="lax")
    return response
