"""Authenticated read-only GitHub data and browser-bound GitHub App OAuth."""

import asyncio
import html
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import HTMLResponse, JSONResponse

from routes.calls import require_api_token
from services.github import GitHubService
from services.github_auth import GitHubError, GitHubOAuth, GitHubSettings, STATE_TTL
from services.web_session import frontend_origins

router = APIRouter(prefix='/api/v1/github', tags=['GitHub'])
AUTH = [Depends(require_api_token)]
COOKIE = 'orbit_github_oauth'
COOKIE_PATH = '/api/v1/github/oauth'
HEADERS = {'Cache-Control': 'no-store', 'Referrer-Policy': 'no-referrer', 'X-Content-Type-Options': 'nosniff'}


async def run(operation):
    try:
        return JSONResponse(await asyncio.to_thread(operation), headers=HEADERS)
    except GitHubError as error:
        raise HTTPException(503, str(error)) from None


@router.get('/status', dependencies=AUTH)
async def status():
    return await run(lambda: GitHubService().status())


@router.post('/oauth/start', dependencies=AUTH)
async def start(request: Request):
    try:
        settings = GitHubSettings.from_env()
        uri = urlsplit(settings.redirect_uri)
        origin = request.headers.get('origin')
        if origin and origin not in {f'{uri.scheme}://{uri.netloc}', *frontend_origins(request)}:
            raise GitHubError('Start GitHub sign-in from your Orbit web application.')
        result = await asyncio.to_thread(lambda: GitHubOAuth(settings).begin())
    except GitHubError as error:
        raise HTTPException(503, str(error)) from None
    response = JSONResponse({'authorization_url': result['authorization_url']}, headers=HEADERS)
    response.set_cookie(COOKIE, result['browser_token'], max_age=STATE_TTL, httponly=True,
                        secure=uri.scheme == 'https', samesite='lax', path=COOKIE_PATH)
    return response


@router.get('/oauth/callback', include_in_schema=False)
async def callback(request: Request):
    query = request.query_params
    try:
        if any(len(query.getlist(key)) > 1 for key in ('state', 'code', 'error')):
            raise GitHubError('GitHub returned ambiguous sign-in parameters. Start again.')
        await asyncio.to_thread(lambda: GitHubOAuth().finish(state=query.get('state'), browser=request.cookies.get(COOKIE), code=query.get('code'), error=query.get('error')))
        message, code = 'GitHub connected. Install the App on your chosen repositories if you have not done so yet.', 200
    except GitHubError as error:
        message, code = str(error), 400
    response = HTMLResponse('<!doctype html><meta name="viewport" content="width=device-width"><title>Orbit · GitHub</title><p>'
                            + html.escape(message) + '</p><a href="/#/connections">Return to Orbit connections</a>',
                            status_code=code, headers={**HEADERS, 'Content-Security-Policy': "default-src 'none'; frame-ancestors 'none'; base-uri 'none'"})
    response.delete_cookie(COOKIE, path=COOKIE_PATH, httponly=True, samesite='lax')
    return response


@router.delete('/connection', dependencies=AUTH, status_code=204)
async def disconnect():
    await asyncio.to_thread(lambda: GitHubService().store.disconnect())
    return Response(status_code=204)


@router.get('/installations', dependencies=AUTH)
async def installations():
    return await run(lambda: GitHubService().installations())


@router.get('/repositories', dependencies=AUTH)
async def repositories(installation_id: int = 0, page: int = 1, limit: int = 20):
    return await run(lambda: GitHubService().repositories(installation_id, page, limit))


@router.get('/repositories/search', dependencies=AUTH)
async def search_repositories(query: str, owner: str = '', installation_id: int = 0, limit: int = 12, include_similar: bool = True):
    return await run(lambda: GitHubService().search_repositories(query, owner=owner, installation_id=installation_id, limit=limit, include_similar=include_similar))


@router.get('/repos/{owner}/{repo}', dependencies=AUTH)
async def repository(owner: str, repo: str):
    return await run(lambda: GitHubService().repository(owner, repo))


@router.get('/repos/{owner}/{repo}/issues', dependencies=AUTH)
async def issues(owner: str, repo: str, page: int = 1, limit: int = 20, state: str = 'open'):
    return await run(lambda: GitHubService().issues(owner, repo, page=page, limit=limit, state=state))


@router.get('/repos/{owner}/{repo}/pulls', dependencies=AUTH)
async def pulls(owner: str, repo: str, page: int = 1, limit: int = 20, state: str = 'open'):
    return await run(lambda: GitHubService().pulls(owner, repo, page=page, limit=limit, state=state))


@router.get('/repos/{owner}/{repo}/issues/{number}', dependencies=AUTH)
async def issue(owner: str, repo: str, number: int):
    return await run(lambda: GitHubService().item(owner, repo, number))


@router.get('/repos/{owner}/{repo}/pulls/{number}', dependencies=AUTH)
async def pull(owner: str, repo: str, number: int):
    return await run(lambda: GitHubService().item(owner, repo, number, kind='pull_request'))


@router.get('/repos/{owner}/{repo}/contents', dependencies=AUTH)
async def contents(owner: str, repo: str, path: str, ref: str = ''):
    return await run(lambda: GitHubService().file(owner, repo, path, ref))
