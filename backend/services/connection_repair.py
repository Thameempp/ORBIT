"""Bounded recovery of configured connections, without replaying user actions."""

import asyncio
from typing import Literal

from integration.google_setup import check_connection
from services.google_auth import GoogleIntegrationError, GoogleSettings, load_credentials
from services.github import GitHubService
from services.github_auth import GitHubError

Provider = Literal['all', 'google', 'github', 'voice']
PROVIDERS = ('google', 'github', 'voice')


def report(provider, status, message, action=None):
    return {'provider': provider, 'status': status, 'message': message, 'action': action}


def failed(provider, error):
    # Never pass raw provider responses, paths or credentials into model/UI output.
    code = getattr(error, 'code', 'unavailable')
    name = 'Google' if provider == 'google' else 'GitHub'
    if code == 'needs_sign_in':
        return report(provider, 'needs_sign_in', f'{name} needs fresh authorization. I preserved your saved connection. Use Reconnect {name} to approve access.', 'sign_in')
    if code == 'needs_setup':
        return report(provider, 'needs_setup', f'{name} app credentials or settings are missing. Configure them in Orbit before reconnecting.', 'open_connections')
    if code in {'permissions', 'resource_unavailable'}:
        return report(provider, 'action_required',
                      f'{name} denied access. Check enabled APIs, app permissions and selected resources in Connections. I cannot grant account permissions for you.', 'open_connections')
    if code == 'rate_limited':
        return report(provider, 'unavailable', f'{name} is rate limited. Wait for the service limit to reset, then ask me to repair the connection again.')
    return report(provider, 'unavailable', f'{name} is still unreachable after a bounded retry. Your credentials and account data were preserved. Try again when the service or network recovers.')


async def repair_google():
    settings = GoogleSettings.from_env()
    # Explicitly refresh even a locally "valid" token: the server may have rejected it.
    await asyncio.to_thread(load_credentials, settings, force_refresh=True)
    result = await check_connection(settings)
    if result['connected']:
        return report('google', 'connected', 'Google connection verified after credential recovery. Gmail, Tasks and Calendar are reachable.')
    errors = [(name, value) for name, value in result.get('services', {}).items() if not value['connected']]
    if not errors:
        raise GoogleIntegrationError('Authorization required', code='needs_sign_in')
    # Preserve partial-service failures; never declare all of Google repaired.
    codes = [value.get('code', 'unavailable') for _, value in errors]
    code = next((code for code in ('needs_sign_in', 'permissions', 'resource_unavailable') if code in codes), 'unavailable')
    failure = failed('google', GoogleIntegrationError('', code=code))
    failure['message'] = 'Still failing: ' + ', '.join(name for name, _ in errors) + '. ' + failure['message']
    return failure


def repair_github():
    service = GitHubService()
    service.store.access_token(service.settings, service.transport, force_refresh=True)
    service.get('/user')  # A token refresh alone is not proof that the API works.
    installations = service.installations()['installations']
    if not installations:
        return report('github', 'action_required', 'GitHub sign-in works, but Orbit has no App installation. Install the App on your chosen repositories in Connections.', 'open_connections')
    # The installation list can span several accounts. Do not change the selection.
    return report('github', 'connected', 'GitHub authorization and App installation access verified. You can retry your read-only lookup.')


def check_voice(voice_error=None):
    from voice.providers import provider_status, refresh_google_credentials, refresh_tts_credentials
    from voice.speech import refresh_speech_credentials
    from services.browser_voice import BrowserVoiceSettings

    refresh_google_credentials()
    refresh_speech_credentials()
    refresh_tts_credentials()
    BrowserVoiceSettings.from_env()
    status = provider_status()
    if not status['configured']:
        return report('voice', 'needs_setup', 'Voice configuration is missing: ' + ', '.join(status['missing_keys']) + '. Add the required keys, then reconnect to Orbit.', 'open_connections')
    if voice_error:
        # Only a sanitized error produced by voice.errors, never arbitrary user text.
        return report('voice', 'action_required', 'The current voice session reported a provider failure. Check the speech provider’s API key permissions, credit limits and availability, then reconnect. Account billing and revoked credentials require your action.', 'open_connections')
    return report('voice', 'configuration_checked',
                  'Voice credentials reloaded and configuration checked. Reconnect to use updated keys. This check does not verify provider billing, generate paid audio, or prove that speech is working.')


async def repair_one(provider, voice_error=None):
    for attempt in range(2):
        try:
            if provider == 'google':
                value = await repair_google()
            elif provider == 'github':
                value = await asyncio.to_thread(repair_github)
            else:
                return check_voice(voice_error)
            if value['status'] != 'unavailable' or attempt:
                return value
        except (GoogleIntegrationError, GitHubError) as error:
            if error.code != 'unavailable' or attempt:
                return failed(provider, error)
        except (OSError, ValueError):
            return report(provider, 'needs_setup', 'Connection settings are incomplete or unavailable. Check your saved configuration in Connections.', 'open_connections')
        await asyncio.sleep(0.25)


async def repair_connections(provider: Provider = 'all', *, voice_error=None):
    if provider not in (*PROVIDERS, 'all'):
        raise ValueError('Choose google, github, voice or all.')
    selected = PROVIDERS if provider == 'all' else (provider,)
    results = await asyncio.gather(*(repair_one(name, voice_error) for name in selected))
    return {'success': all(item['status'] == 'connected' for item in results), 'connections': results,
            'note': 'No email, task, calendar event, repository or failed user action was changed or replayed. A configuration check is not a verified live connection.'}
