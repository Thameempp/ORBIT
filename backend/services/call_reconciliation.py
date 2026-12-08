"""Reconcile SIP calls with authenticated LiveKit and carrier evidence."""

import asyncio
import os
import re
import time

from livekit import api
from twilio.http.http_client import TwilioHttpClient
from twilio.rest import Client

from services.call_store import TERMINAL_STATUSES

CARRIER_FAILURE = TERMINAL_STATUSES - {'completed'}


def carrier_sid(value):
    return value if re.fullmatch(r'CA[0-9a-fA-F]{32}', value or '') else None


def apply_livekit_event(store, event):
    room = event.room.name
    timestamp = event.created_at or time.time()
    if not room.startswith('orbit-outbound-'):
        return
    if event.event == 'room_finished':
        store.provider_event(room=room, status='ended', occurred_at=timestamp)
    if event.event in {'participant_joined', 'participant_left'} and event.participant.identity.startswith('phone-'):
        attributes = event.participant.attributes
        active = attributes.get('sip.callStatus') in {'active', 'automation'}
        status = 'ended' if event.event == 'participant_left' else 'active' if active else 'dialing'
        store.provider_event(room=room, participant=event.participant.identity, status=status,
                             occurred_at=timestamp, answered=active, sip_call_id=attributes.get('sip.callID'),
                             carrier_sid=carrier_sid(attributes.get('sip.twilio.callSid')))


def apply_twilio_status(store, sid, status):
    if not carrier_sid(sid) or status not in TERMINAL_STATUSES | {'in-progress'}:
        return
    state = 'failed' if status in CARRIER_FAILURE else 'active' if status == 'in-progress' else 'completed'
    store.provider_event(carrier_sid=sid, status=state, answered=state in {'active', 'completed'})


def _twilio_record(sid):
    account, secret = os.getenv('TWILIO_ACCOUNT_SID'), os.getenv('TWILIO_AUTH_TOKEN')
    if account and secret:
        client = Client(account, secret, http_client=TwilioHttpClient(timeout=5, max_retries=0))
        return client.calls(sid).fetch().status


async def reconcile_call(store, settings, session):
    sid = carrier_sid(session.get('twilio_call_sid'))
    if sid and (session['status'] == 'unknown' or time.time() - session['updated_at'] > session['max_call_seconds']):
        try:
            carrier_status = await asyncio.to_thread(_twilio_record, sid)
        except Exception:
            carrier_status = None  # An absent or unavailable record is not proof of hangup.
        if carrier_status in TERMINAL_STATUSES:
            await asyncio.to_thread(apply_twilio_status, store, sid, carrier_status)
            return

    # Only an authoritative missing-room response after the provider's configured
    # ringing and call-duration limits is sufficient when no callback arrived.
    end_limit = session['created_at'] + 120 + session['ringing_seconds'] + session['max_call_seconds'] + 60
    if session['status'] not in {'dialing', 'active', 'unknown'} or time.time() < end_limit:
        return
    async with api.LiveKitAPI(url=settings.url, api_key=settings.api_key, api_secret=settings.api_secret) as client:
        rooms = await client.room.list_rooms(api.ListRoomsRequest(names=[session['room_name']]))
        if rooms.rooms:
            try:
                await client.room.get_participant(api.RoomParticipantIdentity(room=session['room_name'],
                                                                            identity=session['participant_identity']))
                return
            except api.TwirpError as error:
                if error.code != 'not_found':
                    raise
    await asyncio.to_thread(store.provider_event, room=session['room_name'], status='ended')
