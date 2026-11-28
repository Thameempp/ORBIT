# Reminder database and rescheduling

Orbit uses `backend/var/automation.sqlite3` as its persistent SQLite reminder
database. The API, automatic monitor and voice worker share this file through
`ORBIT_AUTOMATION_STATE_DB`. Times are stored as UTC timestamps and returned in
`GOOGLE_TIMEZONE`, currently Asia/Kolkata.

Each reminder stores its ID, title, notes, next reminder time, source references,
schedule revision, delivery status, batch association and timestamps. Google
notifications become editable reminders when the monitor queues them. Standalone
local reminders can be created at any future time.

## Initialize or upgrade

From `backend`:

```sh
.venv/bin/python -m integration.database_setup
```

This creates or upgrades the schema in place and preserves existing data. It
does not poll Google or place calls. The file is private and ignored by Git.
`automation_notifications` is the shared reminder/delivery queue; `reminders`
is a read-only SQL view with a `remind_at` column. `reminder_history` records
creation, user changes and call delivery updates. The other automation tables
preserve batches, Google baselines and scheduling overrides.

## API

Restart the API and voice worker. Open `http://127.0.0.1:8001/docs`, authorize
with `ORBIT_API_TOKEN`, and use the **Reminders** endpoints:

| Endpoint | Action |
| --- | --- |
| `POST /api/v1/reminders` | Create a local phone reminder |
| `GET /api/v1/reminders` | Search with `query`, `status`, `limit`, `offset` |
| `GET /api/v1/reminders/{id}` | Read the current time and revision |
| `PATCH /api/v1/reminders/{id}` | Change time, title or notes |
| `POST /api/v1/reminders/{id}/snooze` | Move to a number of minutes from now |
| `POST /api/v1/reminders/{id}/complete` | Complete this local reminder |
| `POST /api/v1/reminders/{id}/cancel` | Cancel this local reminder |
| `GET /api/v1/reminders/{id}/history` | Inspect changes and delivery updates |

Create (replace the date with a future time):

```json
{
  "title": "Finish my report",
  "notes": "Review the figures before submitting",
  "remind_at": "2026-11-04T18:00:00+05:30"
}
```

The response includes an `id`, `revision: 1` and `status: scheduled`. To change
the time, PATCH that ID using its latest revision:

```json
{
  "expected_revision": 1,
  "remind_at": "2026-11-04T20:00:00+05:30"
}
```

The revision becomes `2`. Omitted fields stay unchanged. An empty `notes` value
clears notes; null values are rejected. Times must be in the future and include
a UTC offset. Stale revisions return `409`; fetch the latest record and retry.

To snooze the revised reminder for 30 minutes, POST to its `/snooze` endpoint:

```json
{"expected_revision": 2, "minutes": 30}
```

To cancel or complete it, pass only its current `expected_revision` to that
endpoint. These actions affect Orbit's reminder; they do not complete a Google
task or change a Google calendar event.

## During a call

For calls to the configured owner number, the agent supports:

- “Remind me tomorrow at 6 PM to finish the report.”
- “List my scheduled reminders.”
- “Move the report reminder to tomorrow at 8 PM.”
- “Remind me about this again in 30 minutes.”
- “Change the notes on that reminder.”
- “Cancel that reminder.”

The agent reads the real reminder ID and revision before updating. Automatic
call context includes `reminder_id` and `reminder_revision` for snoozing the
item being discussed without creating a duplicate.

## Scheduling behavior

The scheduler reads the database each poll and checks the due time and revision
again when claiming a reminder. A saved later time replaces the old schedule.
If a call was already claimed or connected, it may continue; responses flag
this with `existing_call_may_continue`. Snoozing detaches the future reminder
from the current call batch, so the old call cannot overwrite the new schedule.
Uncertain call outcomes must be reconciled before scheduling another call.

For a Google-linked reminder, a custom time overrides the default alarm. Other
queued default alerts for that same item are retired, and default alerts are
suppressed through the end of the chosen reminder's local date. Task completion
and event cancellation are still checked before dispatch. A custom calendar
reminder can occur after the original event start. Editing the reminder does
not change the actual Google task deadline or calendar event time.

Local reminders work without Google OAuth. Keep the owner number configured,
`ORBIT_AUTOMATION_ENABLED=true`, and both API and worker online. Google monitoring
still requires OAuth. Calls retain the 30-second notification interval and active-call
guard, so a due reminder may be delayed. Local reminders expire 24 hours after
their chosen time if undelivered. Failed calls are not automatically redialed.

| Public status | Meaning |
| --- | --- |
| `scheduled` | Waiting for its next time |
| `connecting` | Claimed or dispatched to the worker |
| `in_call` | Telephone answered |
| `notified` | Connected call ended; its Google task may still be pending |
| `completed` | User completed this local reminder |
| `canceled` | No further dispatch for this reminder |
| `failed`, `uncertain`, `expired` | Failed delivery, investigation needed or missed delivery window |

`delivery_state` preserves the internal queue state separately from public
status. A revision identifies user changes; delivery progress does not itself
increment it. The database supports the current single-owner deployment on one
machine. Preserve it across restarts and back it up while the API/monitor are
stopped. The separate SIP ledger at `SIP_CALL_STATE_DB` continues to track call
idempotency and worker job claims.
