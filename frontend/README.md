# Orbit workspace

React + TypeScript + Vite frontend for the existing single-owner Orbit backend.
It uses the real FastAPI endpoints, Google OAuth connection, reminder database
and outbound call worker. No separate frontend credentials are needed.

## Run the complete app

From the project root:

```sh
npm --prefix frontend ci
npm --prefix frontend run build
cd backend
.venv/bin/python -m uvicorn main:app --host 127.0.0.1 --port 8001
```

Open **http://127.0.0.1:8001** and enter `ORBIT_API_TOKEN` from `backend/.env`.
FastAPI serves the compiled frontend and the API at the same origin. Restart
the API after the first frontend build so it registers the static files.
The API documentation remains at `/docs`.

Keep your voice worker running in another terminal for phone calls:

```sh
cd backend
.venv/bin/python -u -m voice.agent dev
```

Run only one local `orbit-agent` worker. Two workers can receive different sessions,
so an older process with an exhausted key can cause intermittent recognition failures.
Orbit reloads `ELEVEN_API_KEY` (or `ELEVENLABS_API_KEY`) from `backend/.env` before each
new ElevenLabs speech session. After rotating this key, reconnect the globe;
an already active conversation keeps its original provider connection.
An ElevenLabs quota rejection can refer to a key/workspace limit and does not by itself
prove that your account balance is empty.

The API starts the existing Google automation monitor when
`ORBIT_AUTOMATION_ENABLED=true`. Calls, new reminders and Google changes from
the workspace affect your real account. The assistant pause button in the workspace header persists
in SQLite and takes effect on the next monitor tick; a current call can continue.
Manual calls remain available while automation is paused.

## Develop the frontend

Start the backend on port 8001, then run from the project root:

```sh
npm --prefix frontend run dev
```

Open **http://127.0.0.1:5173**. Vite forwards `/api` to the local backend, so the
browser uses the same-origin session and no API secret is bundled in JavaScript.
Set `ORBIT_API_PROXY` before starting Vite to use another backend address.
For another development browser origin, set `ORBIT_FRONTEND_ORIGIN` in the
backend environment and restart the backend.

Google OAuth still returns to `GOOGLE_OAUTH_REDIRECT_URI` on port 8001. For the
smoothest OAuth flow, use the built frontend on that port. Complete OAuth in
the same browser where you started the connection.

## What is connected

Say **"Please fix the Google connection"**, **"Fix GitHub"**, or **"Fix my connections"**
in a browser voice conversation. Orbit can refresh saved credentials, retry temporary
failures once, and verify live Google/GitHub access. The same recovery is available
under **Connections → Fix connection**, with per-service results beside the voice globe.
If authorization was revoked or permissions are missing, Orbit shows the required
reconnect/setup step; the owner must approve OAuth sign-in. Voice checks reload
configured keys and report setup failures; they do not verify billing or generate
test audio. Recovery does not replay a failed email, task, or calendar write, remove
saved credentials, change providers, or purchase credits. GitHub read tools remain
available after repair within the same browser conversation.

GitHub's read-only connection is available under **Connections → GitHub**. Browse repositories,
filter open/closed issues and pull requests, and read descriptions. Once connected, reconnect
browser voice to ask Orbit about repositories and show fetched results beside the globe.
See [GitHub App setup](../backend/GITHUB_SETUP.md) for the backend credentials and callback URL.

- Overview: live reminder counts, recent calls, Google service status and Talk to Orbit in your browser.
- Reminders: create, search, edit, snooze, complete, cancel and activity history.
- Inbox: Gmail search, plain-text message reading, compose, save draft and send.
- Calendar: weekly agenda, timed event creation and editing in your workspace
  time zone. Edit all-day events in Google Calendar.
- Google Tasks: browse lists, create, edit and complete tasks. Task due dates
  have no time of day; use a reminder for an exact phone call time.
- Calls: explicit outbound call requests, automatically generated idempotency
  keys, live connection status and recent history. The existing backend prunes
  completed/failed call sessions older than 24 hours when a new call is created.
- Connections and settings: Google reconnect, automation status/pause,
  configured voice models and sign out. Global search (Cmd/Ctrl+K) finds reminders.

## Talk to Orbit in the browser

The small **Hands-free** button beside Sessions in the top-right corner starts
continuous listening without holding Space. Click it again to return to
push-to-talk and pause the microphone. Ending the conversation always releases
the microphone.

Choose **Interview** to start a friendly mock interview with hands-free listening,
or say **"Interview me about my projects"** during a conversation. Orbit mixes
personal, project, technical, conceptual, logical and behavioral questions,
adapts follow-ups to your answers, and checks question fingerprints across sessions
to avoid repeating the same question. Tell it your role, stack or focus to tailor
the interview. The current interviewer question appears below the globe.

Interview thinking gaps are 7 seconds for easy questions, 8 for medium questions,
and up to 9–10 for longer or harder questions. These gaps also keep pauses inside
an answer from immediately triggering a reply. After a fully spoken question,
one gentle check-in can offer time or a hint if there is no answer. It does not
fire while the microphone is paused, during speech, or after an interrupted
question. Say **"Give me more thinking time"**, **"Hint"**, **"Skip"**, or
**"Stop the interview"** as needed. Stopping interview mode leaves the normal
assistant available; continuous listening is controlled separately.

The interview history stores only question fingerprints and categories. Normal
conversation retention rules still apply to transcripts. Normal assistant chats
keep their existing turn timing and do not ask interview questions automatically.

The initial signed-in page is `/#/home`. Opening the app without a hash or
following an old `/#/voice` link maps to this home route. Click the centered
particle globe to start, then allow microphone access. Click the sphere again to
end the session. The home globe has a transparent background, with blue and ice-white rings
reacting to the actual microphone signal. The home page shows the animation and a small Orbit/Workspace
header; conversation text, transcript logs and separate control strips appear
only in the workspace voice dialog.

The Workspace link opens reminders, email, calendar and other screens. Its Orbit
logo returns home. From there, Talk to Orbit opens the voice dialog with
**Start conversation**, mute/unmute and captions.
Orbit uses your microphone and speakers through LiveKit. The particle sphere
reads the actual microphone's volume and low/mid/high FFT frequency bands using
Web Audio. It settles in silence and releases its analyser on mute or exit;
this uses the existing microphone track without opening a second capture. Mute/unmute,
End conversation, live captions and agent states are available in the dialog.
Your words appear progressively from partial speech recognition, then settle
into a final phrase in the same row. LiveKit text streams keep user snapshots
and streamed agent replies separate. Scrolling up pauses automatic following.
Use **Enable sound** if your browser blocks speaker playback.

The backend signs a token for a unique `orbit-web-` room, with microphone-only
publishing and a named `orbit-agent` dispatch. No Twilio call is made. Keep the
voice worker running with the same LiveKit project and `LIVEKIT_AGENT_NAME` as
the API. The authenticated owner's existing Google and reminder tools are
available in this conversation. Phone calls remain under the Calls page.

The browser voice API accepts POST `/api/v1/voice/sessions` and
`/api/v1/voice/sessions/`, plus DELETE `/api/v1/voice/sessions/{session_id}`
with or without a trailing slash. Both forms reach the same authenticated
handler without a redirect.

Microphone access requires HTTPS or localhost (`http://127.0.0.1:8001` works on
this computer). Close or end the conversation to release the microphone. Each
conversation lasts up to 10 minutes. Captions are held in the dialog's memory;
the existing voice worker also prints transcripts to its terminal log.

Restart the API and voice worker after backend code changes. The Python CLI's
`dev` command in the installed SDK does not automatically reload source files.

## Sessions

The access token is exchanged for a 12-hour signed, HttpOnly, SameSite=Strict
cookie. It is never saved in localStorage, sessionStorage or a `VITE_` variable.
Changing `ORBIT_API_TOKEN` invalidates existing sessions. API clients can still
use Bearer authentication. Browser writes require an Orbit request header and
an allowed origin. Use HTTPS when deploying beyond localhost.

## Checks

```sh
npm --prefix frontend test
npm --prefix frontend run build
cd backend
.venv/bin/python -m unittest discover -s tests -q
```

Frontend tests use isolated API fixtures; backend tests use temporary databases.
They do not place real calls, send emails or modify your Google account.
