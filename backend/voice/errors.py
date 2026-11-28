"""Report sanitized provider failures even when the audio room closes immediately."""

import asyncio
import json
import logging

VOICE_ERROR_TOPIC = 'orbit.voice.error'


def speech_failure(error):
    kind = getattr(error, 'type', None)
    if kind not in {'stt_error', 'tts_error'} or getattr(error, 'recoverable', True):
        return None
    if kind == 'tts_error':
        status = getattr(getattr(error, 'error', None), 'status_code', None)
        if status in {402, 429}:
            return {'code': 'tts_limit', 'message': 'Speech output was rejected by the provider’s billing or rate limit. Open Connections and use Fix connection to check recovery. Credit limits may need your action in the provider account.'}
        if status in {401, 403}:
            return {'code': 'tts_auth_error', 'message': 'Speech output could not authenticate. Check the TTS API key and permissions, then reconnect. You can use Fix connection in Connections to check recovery.'}
        return {'code': 'tts_unavailable', 'message': 'Speech output is unavailable. Reconnect to Orbit, or use Fix connection in Connections to check recovery.'}
    reason = str(getattr(error, 'error', ''))
    if 'quota_exceeded' in reason:
        return {'code': 'stt_quota_exceeded',
                'message': 'ElevenLabs rejected this speech session with a quota limit. Check this API key’s credit limit, workspace and available Scribe quota, or update ELEVEN_API_KEY in backend/.env, then reconnect.'}
    if 'auth_error' in reason or getattr(getattr(error, 'error', None), 'status_code', None) in {401, 403}:
        return {'code': 'stt_auth_error',
                'message': 'Speech recognition could not authenticate. Check the speech provider API key and its permissions, then restart the voice worker and reconnect.'}
    return {'code': 'stt_unavailable',
            'message': 'Speech recognition stopped responding. Reconnect to Orbit; if it happens again, check the voice worker logs.'}


def attach_browser_voice_errors(ctx, session, browser, store):
    reported = set()
    tasks = set()

    def report(error):
        failure = speech_failure(error)
        if not failure or failure['code'] in reported:
            return
        reported.add(failure['code'])
        try:
            # Persist before the room can close. A separate one-hour metadata
            # table survives short-transcript cleanup, without saving any speech.
            store.save_voice_error(browser['session_id'], **failure)
        except Exception:
            logging.getLogger('orbit.voice').exception('Could not record voice provider failure')

        async def publish():
            try:
                await ctx.room.local_participant.publish_data(
                    json.dumps(failure).encode(), topic=VOICE_ERROR_TOPIC, reliable=True,
                    destination_identities=[browser['participant_identity']])
            except Exception:
                pass  # The authenticated status endpoint still holds the failure.
        task = asyncio.create_task(publish())
        tasks.add(task)
        task.add_done_callback(tasks.discard)

    @session.on('error')
    def on_error(event):
        report(event.error)

    @session.on('close')
    def on_close(event):
        if getattr(event, 'error', None):
            report(event.error)

    async def cleanup(*_):
        for task in list(tasks):
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
    ctx.add_shutdown_callback(cleanup)
