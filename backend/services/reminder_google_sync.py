"""Durable changes to explicitly linked Google Tasks and Calendar reminders."""

import asyncio
import json
import time
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from services.google_auth import GoogleIntegrationError
from services.google_client import resource_id


def queue_change(db, reminder_id, revision, data, action, changes, target, now, timezone_name, scope):
    if not (data.get('task_id') or data.get('event_id')):
        raise ValueError('This reminder has no linked Google task or event.')
    if action in {'complete', 'cancel'} and not (action == 'complete' and data.get('task_id')):
        raise ValueError('Only a linked Google task can be completed from a reminder.')
    job = {'source': {k: data[k] for k in ('task_id', 'task_list_id', 'event_id', 'calendar_id') if k in data},
           'action': action, 'changes': changes, 'target': target.isoformat() if target else None,
           'lead_minutes': data.get('calendar_lead_minutes'), 'zone': timezone_name}
    if target:
        job['changes']['remind_at'] = job['target']
    data['google_sync'] = 'pending'
    data.pop('google_sync_error', None)
    data['local_fields'] = [field for field in data.get('local_fields', []) if field not in changes]
    db.execute("INSERT INTO reminder_google_outbox (reminder_id,revision,job,state,attempts,available,scope) "
               "VALUES (?, ?, ?, 'pending', 0, ?, ?)", (reminder_id, revision, json.dumps(job), now, scope))


def claim(store, scope, now):
    with store.connection() as db:
        if not store.dsn:
            db.execute('BEGIN IMMEDIATE')
        locking = ' FOR UPDATE SKIP LOCKED' if store.dsn else ''
        row = db.execute("SELECT * FROM reminder_google_outbox WHERE scope=? AND state IN ('pending','running') AND available<=? "
                         'ORDER BY available,reminder_id LIMIT 1' + locking, (scope, now)).fetchone()
        if row:
            db.execute("UPDATE reminder_google_outbox SET state='running',attempts=attempts+1,available=? "
                       'WHERE reminder_id=? AND revision=?', (now + 180, row['reminder_id'], row['revision']))
        return dict(row) if row else None


def finish(store, row, state, *, error=None, delay=0):
    with store.connection() as db:
        db.execute('BEGIN IMMEDIATE')
        updated = db.execute('UPDATE reminder_google_outbox SET state=?,available=? WHERE reminder_id=? AND revision=? '
                             "AND state='running' AND attempts=?", (state, time.time() + delay, row['reminder_id'],
                             row['revision'], row['attempts'] + 1)).rowcount
        if not updated or state == 'pending':
            return
        reminder = db.execute('SELECT payload FROM automation_notifications WHERE id=? AND revision=?',
                              (row['reminder_id'], row['revision'])).fetchone()
        if reminder:
            payload = json.loads(reminder[0])
            payload['google_sync'] = state
            if error:
                payload['google_sync_error'] = error
            job = json.loads(row['job'])
            if state == 'synced' and job['target']:
                local_date = datetime.fromisoformat(job['target']).astimezone(ZoneInfo(job['zone'])).date().isoformat()
                if payload.get('event_id') and payload.get('start', {}).get('dateTime'):
                    payload['schedule_overridden'] = False
                else:
                    # Tasks and all-day events can mirror the date, while Orbit
                    # keeps the requested local call time on that date.
                    payload['synced_local_date'] = local_date
            db.execute('UPDATE automation_notifications SET payload=? WHERE id=? AND revision=?',
                       (json.dumps(payload), row['reminder_id'], row['revision']))


def source_route(source):
    if source.get('task_id'):
        return 'tasks', f"/lists/{resource_id(source['task_list_id'])}/tasks/{resource_id(source['task_id'])}"
    return 'calendar', f"/calendars/{resource_id(source['calendar_id'])}/events/{resource_id(source['event_id'])}"


def calendar_dates(event, when, lead_minutes):
    start, end = event['start'], event['end']
    if 'date' in start:
        duration = date.fromisoformat(end['date']) - date.fromisoformat(start['date'])
        return {'start': {'date': when.date().isoformat()}, 'end': {'date': (when.date() + duration).isoformat()}}
    duration = datetime.fromisoformat(end['dateTime']) - datetime.fromisoformat(start['dateTime'])
    target = when + timedelta(minutes=lead_minutes or 0)
    return {'start': {'dateTime': target.isoformat()}, 'end': {'dateTime': (target + duration).isoformat()}}


def equal_field(current, desired):
    if isinstance(desired, dict):
        if 'dateTime' in desired and 'dateTime' in current:
            return datetime.fromisoformat(current['dateTime']) == datetime.fromisoformat(desired['dateTime'])
        return all(current.get(key) == value for key, value in desired.items())
    return current == desired


async def apply(client, job, lead_minutes):
    service, route = source_route(job['source'])
    current = await client.request(service, 'GET', route)
    if current.get('deleted') or current.get('status') == 'cancelled':
        raise GoogleIntegrationError('The linked Google item was removed.', code='resource_unavailable')
    mapping = {'title': 'title', 'notes': 'notes'} if service == 'tasks' else {'title': 'summary', 'notes': 'description'}
    body = {remote: job['changes'][field] for field, remote in mapping.items() if field in job['changes']}
    if job['action'] == 'complete':
        body['status'] = 'completed'
    if job['target']:
        when = datetime.fromisoformat(job['target']).astimezone(ZoneInfo(job['zone']))
        if service == 'tasks':
            body['due'] = when.date().isoformat() + 'T00:00:00.000Z'
        else:
            lead = job['lead_minutes'] if job['lead_minutes'] is not None else lead_minutes
            body.update(calendar_dates(current, when, lead))
    if all(equal_field(current.get(key, {} if isinstance(value, dict) else None), value) for key, value in body.items()):
        return
    if not current.get('etag'):
        raise GoogleIntegrationError('Google did not return an edit version for this item.', code='conflict')
    await client.request(service, 'PATCH', route, body=body, headers={'If-Match': current['etag']},
                         params={'sendUpdates': 'none'} if service == 'calendar' else None)


async def drain(store, client, lead_minutes, scope):
    for _ in range(5):
        row = await asyncio.to_thread(claim, store, scope, time.time())
        if row is None:
            return
        try:
            await apply(client, json.loads(row['job']), lead_minutes)
        except (GoogleIntegrationError, ValueError, KeyError) as error:
            terminal = getattr(error, 'code', '') in {'resource_unavailable', 'needs_sign_in', 'permissions', 'conflict'}
            if terminal or row['attempts'] >= 2 or not isinstance(error, GoogleIntegrationError):
                await asyncio.to_thread(finish, store, row, 'failed', error='Review the linked item in Google and retry the edit.')
            else:
                await asyncio.to_thread(finish, store, row, 'pending', delay=15 * 2 ** row['attempts'])
        else:
            await asyncio.to_thread(finish, store, row, 'synced')
