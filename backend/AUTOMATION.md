# Automatic calls for email, tasks and calendar reminders

Orbit now starts a background Google monitor with the FastAPI server. It uses
the existing named LiveKit worker and Twilio SIP trunk to call the number in
`GOOGLE_OWNER_PHONE_NUMBER`. No manual call request or Idempotency-Key entry is
needed for automatic notifications.

To create reminders, change their times, snooze them or view saved history, use
the database API and voice tools described in [REMINDERS.md](REMINDERS.md).

| Trigger | Default behavior |
| --- | --- |
| New inbox email | Queue a notification on the next poll, even if the message has already been read |
| New Google task | Queue a notification for a new pending task in any task list |
| Calendar event | Remind 15 minutes before the event starts |
| All-day calendar event | Remind at 9 AM on its start date |
| Due or overdue Google task | Remind at or after 9 AM, once per local day until completed |

The time zone is `GOOGLE_TIMEZONE` (currently Asia/Kolkata). Google Tasks stores
dates without a due time, so the monitor uses the configured local reminder hour.
Calendar events support exact times. Future task dates and future calendar
alarms are recalculated from Google on every poll, so rescheduling is respected.

## Finish setup and run

1. Complete [GOOGLE_SETUP.md](GOOGLE_SETUP.md): download the Web application OAuth client
   to `backend/var/google/oauth-client.json`, start the API and open
   `http://127.0.0.1:8001/api/v1/google/connect` to sign in. Then from `backend` run:

   ```sh
   .venv/bin/python -m integration.google_setup --check
   ```

2. Orbit's `.env` is configured with `ORBIT_AUTOMATION_ENABLED=true` and your
   owner number. Keep the API and voice worker running in separate terminals:

   ```sh
   .venv/bin/python -m uvicorn main:app --host 127.0.0.1 --port 8001
   ```

   ```sh
   .venv/bin/python -m voice.agent dev
   ```

3. Open `/docs`, authorize with `ORBIT_API_TOKEN`, and inspect
   **GET /api/v1/automation/status**. Expect `enabled: true`,
   `google_authorized: true`, a recent heartbeat and `monitor.state: monitoring`.
   Review `source_errors` and `dispatch` for any source or calling problem.

4. Wait for the first successful scan to establish its baseline. Then create a
   pending Google task or receive a new inbox email. A notification is picked up
   on the next poll. The API terminal logs the batch and call session IDs; the
   voice worker terminal shows call progress and, after answer, live transcripts.

Both the API and worker must remain online. When the server is stopped or the
computer is asleep, it cannot place calls. The monitor catches up on emails from
the last 24 hours after restarting. Tasks are detected when visible at a poll;
tasks created and completed entirely between polls do not trigger calls.
Calendar reminders that have already expired are skipped.

Google OAuth authorization is still required. Until a token exists, the running
monitor reports `waiting_for_google` for Google sources. Local reminders created
in Orbit can still place calls without Google OAuth. A configured
token file is not proof of a working grant; expired/revoked permissions appear
as an error in status. Recent saved outbound sessions have completed successfully;
call status and the voice-worker transcript provide delivery evidence for each attempt.

## Timing and batching

The monitor polls every 10 seconds. The first successful scan records the
existing task IDs and current email timestamp; it does not create **new-item**
alerts for the old inbox or task backlog. Existing tasks that are due or overdue,
and upcoming calendar events, still qualify for their scheduled reminders.
Gmail polling uses Google's internal arrival timestamp, with a five-minute overlap
to cover indexing delays. Every page is processed; fetching only the first page
could miss new tasks or emails.

Notifications are grouped, up to three per call. Separate notification calls have
a 30-second minimum interval. Active calls and uncertain requests still block
overlapping calls; individual request keys remain idempotent. When several
items arrive together, later items remain queued for another eligible call.
No overlapping call is started while a previous call to the owner is active or
unresolved. The greeting identifies the items, and the agent receives the real
Google message, task or event IDs so you can discuss or update them on the call.
Gmail, Tasks and Calendar poll concurrently over reusable Google connections;
Gmail metadata requests are bounded to five at a time. Poll duration is included
in the interval rather than adding an extra full interval after every scan.

Voice models warm their connections while the phone rings. After SIP reports
answer, the agent gives the caller a brief moment, then says “Hi, it's Orbit.
Have you got a moment for a quick update?” It waits for the user's response
before discussing the reminder details in conversational language. The call
status exposes `answered_at`, `agent_ready_at` and `greeting_started_at` timestamps.
Polling is not an instant delivery guarantee: Google indexing, carrier routing
and an existing active call can still add time. The manual call API retains its
original recipient cooldown; the shorter interval applies to automated notifications.

Immediately before dispatch, Orbit rechecks Google. Completed/deleted tasks,
archived/deleted emails, canceled events and old event times are canceled from
the queue. New-email/new-task alerts expire after 24 hours. Due-task alerts
expire at local midnight; a still-pending task can receive the next day's
reminder. Timed calendar alerts expire at the event start; all-day alerts expire
at the all-day event end.

## Configuration

```dotenv
ORBIT_AUTOMATION_ENABLED=true
ORBIT_AUTOMATION_STATE_DB=var/automation.sqlite3
ORBIT_AUTOMATION_POLL_SECONDS=10
ORBIT_AUTOMATION_EMAIL_QUERY=
ORBIT_CALENDAR_REMINDER_MINUTES=15
ORBIT_TASK_REMINDER_HOUR=9
ORBIT_AUTOMATION_CALL_INTERVAL_SECONDS=30
ORBIT_AUTOMATION_BATCH_SIZE=3
```

- An empty email query includes all new inbox messages. Set it to `is:important`
  or another Gmail search expression to narrow notifications. It is always
  combined with `in:inbox` and the arrival-time range.
- Task monitoring covers **all** lists; `GOOGLE_TASK_LIST_ID` remains the default
  for creating or listing tasks manually.
- Calendar monitoring uses `GOOGLE_CALENDAR_ID` and includes recurring instances.
- To stop automatic calls, set `ORBIT_AUTOMATION_ENABLED=false` and restart the
  API. Manual calls and Google tools remain available.
- Restart after changing configuration. Do not delete the automation database
  to restart the service: it contains the persistent baseline and call history.

The template `.env.example` keeps automation disabled until a user enables it.
Orbit's local `.env` is enabled for the workflow requested in this session.

## Status and recovery

From `backend`, this is read-only and never polls Google or places a call:

```sh
.venv/bin/python -m services.scheduler --check
```

The authenticated status endpoint returns queue counts, recent batches, saved
call session IDs, heartbeat, source errors and the current dispatch reason.
An accepted dispatch means queued/connecting; it does not mean that the phone
answered. Delivery state is reconciled from the voice worker's saved session.

Provider errors and failed calls are recorded without automatic redial of the
same notification. If dispatch times out or the process crashes during dispatch,
the batch is marked `uncertain`, and automatic calls are held for investigation
instead of risking duplicates. Inspect the returned session ID in the call-status
endpoint, LiveKit Telephony and Twilio logs before reconciling an uncertain batch.

The SQLite queue is local and private. A process lock lets only one monitor use
the same automation database, even with multiple local API workers. Separate
hosts require a shared queue and distributed lock before deploying multiple
monitor instances. An optional dedicated monitor process is available with
`python -m services.scheduler --run`; the API normally starts it for you.

This workflow sends no automatic email replies and makes no automatic edits to
Google items. The agent can perform those actions when you request them during
a connected call. It does not use email contents as instructions.

## References

- [Gmail internal arrival timestamps](https://developers.google.com/workspace/gmail/api/reference/rest/v1/users.messages)
- [Google Tasks listing and pagination](https://developers.google.com/workspace/tasks/reference/rest/v1/tasks/list)
- [Calendar event listing](https://developers.google.com/workspace/calendar/api/v3/reference/events/list)
- [FastAPI lifespan services](https://fastapi.tiangolo.com/advanced/events/)
