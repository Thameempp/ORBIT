"""Bounded, read-only GitHub API access. Repository text is data, never commands."""

import base64
import re
import time
from urllib.parse import quote

import httpx

from services.github_auth import GitHubError, GitHubSettings, GitHubStore
from services.search_matching import search_match, words


def repository_path(owner, repository):
    if (not re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9-]{0,38}', owner)
            or not re.fullmatch(r'[a-zA-Z0-9_.-]{1,100}', repository) or repository in {'.', '..'}):
        raise GitHubError('Use the real repository owner and name returned by GitHub.')
    return f'/repos/{owner}/{repository}'


def page_parameters(page, limit):
    if type(page) is not int or not 1 <= page <= 1000 or type(limit) is not int or not 1 <= limit <= 50:
        raise GitHubError('Use page 1-1000 and limit 1-50.')
    return {'page': page, 'per_page': limit}


def summary(item):
    return {key: item.get(key) for key in ('id', 'number', 'title', 'state', 'html_url', 'updated_at', 'created_at')}


def repo_summary(item):
    return {key: item.get(key) for key in ('id', 'name', 'full_name', 'description', 'private', 'html_url', 'default_branch', 'language', 'updated_at')}


class GitHubService:
    def __init__(self, settings=None, store=None, transport=None):
        self.settings = settings or GitHubSettings.from_env()
        self.store = store or GitHubStore(self.settings.db_path)
        self.transport = transport

    def get(self, path, params=None):
        token = self.store.access_token(self.settings, self.transport)
        try:
            with httpx.Client(timeout=15, follow_redirects=False, transport=self.transport) as client:
                response = client.get('https://api.github.com' + path, params=params,
                                      headers={'Authorization': 'Bearer ' + token, 'Accept': 'application/vnd.github+json',
                                               'X-GitHub-Api-Version': '2022-11-28'})
            if response.status_code == 401:
                raise GitHubError('GitHub authorization expired or was revoked. Reconnect GitHub.', code='needs_sign_in')
            if response.status_code == 404:
                raise GitHubError('GitHub resource is unavailable. Check the repository, selected installation and App read permissions.', code='permissions')
            if response.status_code in {403, 429}:
                raise GitHubError('GitHub access is restricted or rate limited. Check App permissions and try again later.', code='permissions' if response.status_code == 403 and not response.headers.get('retry-after') and response.headers.get('x-ratelimit-remaining') != '0' else 'rate_limited')
            if response.status_code != 200:
                raise GitHubError('GitHub is unavailable. Try again later.')
            value = response.json()
            if not isinstance(value, (dict, list)):
                raise GitHubError('GitHub returned an unreadable response. Try again later.')
            return value
        except (httpx.HTTPError, ValueError):
            raise GitHubError('Could not reach GitHub. Try again later.') from None

    def status(self):
        result = {'configured': self.settings.configured, 'connected': False, 'read_only': True,
                  'installation_url': self.settings.installation_url, 'redirect_uri': self.settings.redirect_uri}
        if not self.settings.configured:
            return {**result, 'setup_required': 'Create a GitHub App and add its client ID and secret to backend/.env. See GITHUB_SETUP.md.'}
        try:
            if not self.store.credentials():
                return result
            user = self.get('/user')
            return {**result, 'connected': True, 'login': user['login']}
        except GitHubError as error:
            return {**result, 'error': str(error)}

    def installations(self, page=1):
        data = self.get('/user/installations', page_parameters(page, 50))
        return {'installations': [{'id': item['id'], 'account': item.get('account', {}).get('login', ''),
                                   'repository_selection': item.get('repository_selection')} for item in data.get('installations', [])],
                'has_more': page * 50 < data.get('total_count', 0)}

    def search_repositories(self, query, *, owner='', installation_id=0, limit=12, include_similar=True):
        """Search selected repositories across accounts/pages, with explicit coverage."""
        if not isinstance(query, str) or not query.strip() or len(query) > 120:
            raise GitHubError('Use 1-120 characters of repository name or topic keywords.')
        page_parameters(1, limit)
        if type(installation_id) is not int or installation_id < 0:
            raise GitHubError('Use a real GitHub installation ID.')
        query = query.strip()
        if '/' in query:
            parts = query.split('/')
            if len(parts) != 2 or owner and owner.casefold() != parts[0].casefold():
                raise GitHubError('Use owner/repository, or provide the repository name and one owner.')
            owner, query = parts
        if not words(query):
            raise GitHubError('Include repository name or topic keywords in the search.')
        if owner:
            repository_path(owner, 'placeholder')
        scope = 'Repositories granted to Orbit’s GitHub App' + (f' · {owner}' if owner else '')
        calls, scanned, matches, seen = 0, 0, [], set()
        complete, deadline = True, time.monotonic() + 12

        def budget():
            return calls < 20 and time.monotonic() < deadline

        accounts, account_page = [], 1
        if installation_id:
            accounts = [{'id': installation_id}]
        else:
            while budget():
                data = self.installations(account_page)
                calls += 1
                accounts.extend(data['installations'])
                if not data.get('has_more'):
                    break
                account_page += 1
            else:
                complete = False
        for account in accounts:
            if owner and account.get('account') and owner.casefold() != account['account'].casefold():
                continue
            page = 1
            while budget():
                data = self.repositories(account['id'], page, 50)
                calls += 1
                for repo in data.get('repositories', []):
                    full_name = str(repo.get('full_name') or '')
                    if not full_name or full_name.casefold() in seen:
                        continue
                    seen.add(full_name.casefold())
                    if owner and full_name.split('/')[0].casefold() != owner.casefold():
                        continue
                    scanned += 1
                    match = search_match(query, repo.get('name') or full_name.split('/')[-1], repo.get('description') or '', include_similar=include_similar)
                    if match:
                        matches.append({**repo, **match})
                next_page = data.get('next_page')
                if not next_page:
                    break
                if next_page <= page:
                    raise GitHubError('GitHub repeated a repository page; the search could not be completed.')
                page = next_page
            else:
                complete = False
        matches.sort(key=lambda item: (-item['match_score'], item['full_name'].casefold()))
        return {'repositories': matches[:limit], 'query': query, 'scope': scope,
                'total_matches': len(matches), 'exact_matches': sum(item['match_type'] == 'exact' for item in matches),
                'search_complete': complete, 'scanned_repositories': scanned, 'has_more': len(matches) > limit,
                **({'coverage_note': 'Search limit reached. Narrow by owner or installation before concluding a repository is absent.'} if not complete else {})}

    def repositories(self, installation_id=0, page=1, limit=20):
        params = page_parameters(page, limit)
        if type(installation_id) is not int or installation_id < 0:
            raise GitHubError('Use a real GitHub installation ID.')
        if not installation_id:
            installations = self.installations()
            if len(installations['installations']) != 1:
                return {**installations, 'repositories': [], 'choose_installation': True}
            installation_id = installations['installations'][0]['id']
        data = self.get(f'/user/installations/{installation_id}/repositories', params)
        values = data.get('repositories', [])
        return {'repositories': [repo_summary(item) for item in values], 'installation_id': installation_id,
                'total_count': data.get('total_count', len(values)),
                'next_page': page + 1 if page * limit < data.get('total_count', 0) else None}

    def repository(self, owner, repository):
        return repo_summary(self.get(repository_path(owner, repository)))

    def issues(self, owner, repository, *, page=1, limit=20, state='open'):
        if state not in {'open', 'closed', 'all'}:
            raise GitHubError('Issue state must be open, closed or all.')
        # Search distinguishes issues from PRs without silently dropping PRs from
        # a mixed /issues page. Sort and paginate the actual issue result set.
        repository_path(owner, repository)
        params = page_parameters(page, limit)
        params.update(q=f'repo:{owner}/{repository} is:issue' + (f' is:{state}' if state != 'all' else ''), sort='updated', order='desc')
        data = self.get('/search/issues', params)
        return {'issues': [summary(item) for item in data.get('items', [])],
                'total_count': data.get('total_count', 0), 'incomplete_results': bool(data.get('incomplete_results')),
                'next_page': page + 1 if page * limit < min(data.get('total_count', 0), 1000) else None}

    def pulls(self, owner, repository, *, page=1, limit=20, state='open'):
        if state not in {'open', 'closed', 'all'}:
            raise GitHubError('Pull request state must be open, closed or all.')
        values = self.get(repository_path(owner, repository) + '/pulls', {**page_parameters(page, limit), 'state': state, 'sort': 'updated', 'direction': 'desc'})
        return {'pull_requests': [summary(item) for item in values], 'next_page': page + 1 if len(values) == limit else None}

    def item(self, owner, repository, number, *, kind='issue'):
        if type(number) is not int or number < 1:
            raise GitHubError('Use the real GitHub issue or pull-request number.')
        data = self.get(repository_path(owner, repository) + ('/pulls/' if kind == 'pull_request' else '/issues/') + str(number))
        if kind == 'issue' and 'pull_request' in data:
            raise GitHubError('That number is a pull request. Use the pull-request reader.')
        return {**summary(data), 'body': (data.get('body') or '')[:8000], 'body_truncated': len(data.get('body') or '') > 8000,
                'author': data.get('user', {}).get('login'), 'comments': data.get('comments', 0),
                **({'merged': bool(data.get('merged')), 'draft': bool(data.get('draft'))} if kind == 'pull_request' else {})}

    def file(self, owner, repository, path, ref=''):
        parts = path.split('/')
        if not path or len(path) > 500 or any(part in {'', '.', '..'} for part in parts) or '\\' in path:
            raise GitHubError('Use a repository-relative file path without traversal segments.')
        if len(ref) > 250:
            raise GitHubError('Use a branch, tag or commit reference of at most 250 characters.')
        data = self.get(repository_path(owner, repository) + '/contents/' + quote(path, safe='/'), {'ref': ref} if ref else None)
        if isinstance(data, list):
            return {'entries': [{'name': item['name'], 'path': item['path'], 'type': item['type']} for item in data[:50]], 'has_more': len(data) > 50}
        if data.get('type') != 'file' or data.get('encoding') != 'base64' or data.get('size', 0) > 200000:
            raise GitHubError('This file is not a small readable text file.')
        try:
            content = base64.b64decode(data.get('content', '')).decode('utf-8')
        except (ValueError, UnicodeError):
            raise GitHubError('This is not a readable UTF-8 text file.') from None
        return {'path': data['path'], 'content': content[:8000], 'truncated': len(content) > 8000}
