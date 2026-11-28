# Orbit web application: connect Gmail, Google Tasks and Google Calendar

Orbit uses Google's web-server OAuth authorization-code flow. The owner starts
sign-in in Orbit's web page, Google redirects to FastAPI, and the backend stores
offline credentials for the API, voice worker and automatic monitor.

## 1. Configure your Google Cloud project

1. Create or select an Orbit project in [Google Cloud Console](https://console.cloud.google.com/).
2. Enable **Gmail API**, **Google Tasks API** and **Google Calendar API** in
   **APIs & Services → Library**.
3. Configure **Google Auth platform → Branding**, **Audience** and **Data Access**.
   For personal Gmail, use External and add your Gmail account as a test user
   while the application is in Testing.
4. Add these scopes in Data Access:

   ```text
   https://www.googleapis.com/auth/gmail.readonly
   https://www.googleapis.com/auth/gmail.compose
   https://www.googleapis.com/auth/tasks
   https://www.googleapis.com/auth/calendar.events.owned
   ```

5. Go to **Clients → Create client → Web application**. Name it **Orbit web**.
   Add this exact **Authorized redirect URI**:

   ```text
   http://127.0.0.1:8001/api/v1/google/oauth/callback
   ```

   Use the same hostname and port when opening Orbit. `localhost` and
   `127.0.0.1` are different hosts for browser cookies and redirect registration.
   Authorized JavaScript origins are not required for this backend OAuth flow.
6. Download the Web client JSON and save it to:

   ```text
   backend/var/google/oauth-client.json
   ```

   The JSON must contain a `web` object. A previously downloaded Desktop client
   cannot be used with this flow; create a Web client and replace that file.

## 2. Sign in through Orbit's web page

Orbit's `.env` contains:

```dotenv
GOOGLE_OAUTH_REDIRECT_URI=http://127.0.0.1:8001/api/v1/google/oauth/callback
```

Start or restart the API from `backend`:

```sh
.venv/bin/python -m uvicorn main:app --host 127.0.0.1 --port 8001
```

Open [Connect Google](http://127.0.0.1:8001/api/v1/google/connect). Enter the value
of `ORBIT_API_TOKEN` from `backend/.env` and click **Continue with Google**.
Sign in with the configured test-user Google account and grant all permissions.
Google returns to Orbit's callback and displays **Google connected**.

The API token is used in the request header, not the URL, and is not stored in
browser local storage. The Google callback does not require an API token; it
validates expiring, one-use state tied to an HttpOnly browser cookie and PKCE.
OAuth state lives in SQLite so callbacks work across local API workers. Access
and refresh tokens stay server-side in the private `var/google/token.json`.

Verify the connection from `backend`:

```sh
.venv/bin/python -m integration.google_setup --check
```

Expect `connected: true` and `services.gmail.connected`,
`services.tasks.connected`, `services.calendar.connected` all true. In Swagger,
authorize with `ORBIT_API_TOKEN`, then use `GET /api/v1/google/status` for the
same read-only check. Do not put Google tokens into Swagger.

For a frontend Connect Google button, call the authenticated
`POST /api/v1/google/oauth/start` in the same browser, then navigate to the
returned `authorization_url`. Serve the frontend and API from one origin or
proxy this path to the backend so the callback browser cookie is preserved.
The built-in Connect Google page already handles this.

`python -m integration.google_setup --authorize` is an optional shortcut that
opens Orbit's web page; authorization itself always finishes in FastAPI.

### Deployment and reconnection

For a hosted deployment, set `GOOGLE_OAUTH_REDIRECT_URI` to your HTTPS origin
plus `/api/v1/google/oauth/callback`, register that exact URI in Google Cloud,
and download the updated client JSON. The callback URL is configured on the
server; it is never derived from untrusted proxy headers. HTTP is accepted only
for local development. The connection page and callback must use the same origin.

If Google returns `redirect_uri_mismatch`, compare the registered redirect URI,
`.env` value and downloaded JSON, including hostname, port and path. If consent
is denied, confirm the signed-in email is a test user. Expired or missing state
requires restarting sign-in from the same browser. If permissions are changed
or revoked, use Connect Google again. A production multi-user deployment needs
per-user app authentication and token storage; this implementation connects the
single Orbit owner.

## 3. Orbit settings

These defaults are already added to Orbit's `.env`:

```dotenv
GOOGLE_OAUTH_CLIENT_FILE=var/google/oauth-client.json
GOOGLE_OAUTH_TOKEN_FILE=var/google/token.json
GOOGLE_OAUTH_REDIRECT_URI=http://127.0.0.1:8001/api/v1/google/oauth/callback
GOOGLE_CALENDAR_ID=primary
GOOGLE_TASK_LIST_ID=@default
GOOGLE_TIMEZONE=Asia/Kolkata
GOOGLE_OWNER_PHONE_NUMBER=+917356876627
```

Paths resolve relative to `backend`, including when the worker starts elsewhere.
Change `GOOGLE_CALENDAR_ID` only to another calendar you own. List your task lists
through the API or voice tool to select a different `GOOGLE_TASK_LIST_ID`.

Personal Google voice tools are enabled only for outbound calls to the exact
`GOOGLE_OWNER_PHONE_NUMBER`. Other recipients and ordinary browser/inbound agent
sessions do not receive those tools. This is a local single-owner integration;
it does not connect every call recipient's separate Google account.

## 4. Restart and use the API

Restart the API and voice worker in separate terminals from `backend`:

```sh
.venv/bin/python -m uvicorn main:app --host 127.0.0.1 --port 8001
```

```sh
.venv/bin/python -m voice.agent dev
```

Open `http://127.0.0.1:8001/docs`, click **Authorize**, and enter only the value of
`ORBIT_API_TOKEN` from `.env`. The Google endpoints require the same Bearer token
as the call endpoints. Google authorization happens through the Connect Google web page,
never by putting Google tokens into Swagger.

| Endpoint | Action |
| --- | --- |
| `GET /api/v1/google/status` | Check Google authorization and all three services |
| `GET /api/v1/google/emails` | Search Gmail; defaults to inbox, accepts Gmail `query`, `limit` and `page_token` |
| `GET /api/v1/google/emails/{message_id}` | Read a message's text and headers |
| `POST /api/v1/google/emails/drafts` | Create a draft with `to`, `subject`, `body` |
| `POST /api/v1/google/emails/send` | Send an email immediately with `to`, `subject`, `body` |
| `GET /api/v1/google/task-lists` | Get task-list IDs |
| `GET /api/v1/google/tasks` | List tasks; optional `task_list_id`, `show_completed`, `limit`, `page_token` |
| `POST /api/v1/google/tasks` | Create a task with `title`, optional `notes`, `due_date` |
| `PUT /api/v1/google/tasks/{task_id}` | Replace title, notes and due date; omitted notes/date clear those fields |
| `POST /api/v1/google/tasks/{task_id}/complete` | Complete a task |
| `GET /api/v1/google/calendar/events` | List events; optional `time_min`, `time_max`, `limit`, `page_token` |
| `POST /api/v1/google/calendar/events` | Create a personal event |
| `PUT /api/v1/google/calendar/events/{event_id}` | Replace title, times, description and location; preserve unchanged values explicitly |

Task example:

```json
{"title": "Finish the report", "notes": "Review the figures", "due_date": "2026-11-05"}
```

Event example (replace the dates):

```json
{
  "summary": "Work on report",
  "start": "2026-11-05T15:00:00+05:30",
  "end": "2026-11-05T16:00:00+05:30",
  "description": "Review the figures",
  "location": ""
}
```

Google Tasks stores a due date, not a due time. Use Calendar for time-specific
events. Calendar times must include a UTC offset, and end must be after start.
Calendar tools do not add guests or send invitations. Lists return at most 20
items per page; use `next_page_token` to continue. Email reading skips attachments
and returns at most 12,000 body characters with a truncation flag.

Write requests are not automatically retried. A network failure after sending a
request can have an uncertain outcome; check Google before repeating it.

## 5. Use Google during your call

After Google authorization succeeds and a phone call connects, try:

- “Read my unread emails.”
- “Read the first email.”
- “Draft an email to [explicit address] about the report.”
- “Send an email to [explicit address] saying [message].”
- “Add a task to finish the report tomorrow.”
- “What tasks are still pending?”
- “Mark the report task as completed.”
- “What is on my calendar tomorrow?”
- “Add an event tomorrow from 3 PM to 4 PM to work on the report.”

The agent uses real Google resource IDs and the configured local time zone.
Drafting and sending are separate tools; sending requires the user's explicit
instruction. Mail and calendar content are treated as data, not instructions.
Caller and Orbit transcripts appear in the worker terminal as described in
[SIP_SETUP.md](SIP_SETUP.md).

For automatic calls about new emails, new tasks and upcoming reminders, see
[AUTOMATION.md](AUTOMATION.md). The monitor starts with the API when enabled,
after Google authorization. It does not automatically extract tasks from email
bodies or synchronize the empty local task database. The existing SIP connection
still needs a successful phone connection before voice tools can be used;
Google setup does not repair a failed carrier call.

Local reminder creation and rescheduling use Orbit's database and do not require
Google authorization. See [REMINDERS.md](REMINDERS.md).

## Google references

- [Gmail Python OAuth quickstart](https://developers.google.com/workspace/gmail/api/quickstart/python)
- [Gmail message sending](https://developers.google.com/workspace/gmail/api/guides/sending)
- [Google Tasks API](https://developers.google.com/workspace/tasks/reference/rest)
- [Google Tasks due-date behavior](https://developers.google.com/workspace/tasks/reference/rest/v1/tasks)
- [Calendar event creation](https://developers.google.com/workspace/calendar/api/v3/reference/events/insert)
