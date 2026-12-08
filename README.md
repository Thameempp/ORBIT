# Orbit

Your personal voice assistant and workspace for Gmail, Google Tasks, Calendar
and phone reminders. FastAPI serves the workspace, and the voice worker handles
LiveKit/Twilio calls. A shared PostgreSQL database can run the reminder queue,
outbound call ledger, and voice latency storage.

See [workflow.md](workflow.md) for the complete MVP workflow, architecture diagrams, and implementation order.
See [Orbit Voice and Reliability Guide](ORBIT_RELIABILITY_GUIDE.md) for latency profiles, call recovery, Google reminder sync, and the PostgreSQL migration.

## Features

- **Voice assistant** — browser and phone voice with LiveKit, ElevenLabs speech recognition, Gemini, and Cartesia speech synthesis
- **Gmail integration** — read emails, extract tasks, and send replies
- **Google Tasks & Calendar** — create, update, and complete tasks and events
- **Automated reminders** — scheduled phone calls for pending tasks
- **LLM task extraction** — natural-language input converted into structured tasks
- **Live particle sphere** — visual microphone feedback on the home page
- **Single-owner workspace** — secured with a personal API token
- **Automation mode** — optional Google monitoring with auto-call support

## Open the workspace

Requires Node.js 22.12+ and the configured Python environment in `backend/.venv`.

```sh
npm --prefix frontend ci
npm --prefix frontend run build
cd backend
.venv/bin/python -m uvicorn main:app --host 127.0.0.1 --port 8001
```

Open **http://127.0.0.1:8001**. Sign in using `ORBIT_API_TOKEN` from
`backend/.env`. Use your existing Google connection, or visit Connections to
connect Gmail, Tasks and Calendar. This is a single-owner workspace.

For calling, also run the voice worker in a separate terminal:

```sh
cd backend
.venv/bin/python -u -m voice.agent dev
```

The initial page is `/#/home`, with a centered blue voice sphere. Click it to
start a browser voice conversation, allow microphone access, and click it again
to end the session. Old `/#/voice` links map to home. The
particle sphere responds to your actual microphone's volume and frequencies.
Use the Workspace link to open your reminders, email and calendar.
Phone calls are available separately on the Calls page.

The API starts automatic Google monitoring when `ORBIT_AUTOMATION_ENABLED=true`.
Use `ORBIT_GOOGLE_REMINDER_SYNC_ENABLED=true` for sync without automatic calling.
The reminder editor offers an explicit option to update the linked Google item.

- [Frontend development, features and testing](frontend/README.md)
- [Google setup](backend/GOOGLE_SETUP.md)
- [GitHub setup — read repositories, issues and pull requests](backend/GITHUB_SETUP.md)
- [SIP setup](backend/SIP_SETUP.md)
- [Automatic calls](backend/AUTOMATION.md)

The workspace uses your real account. Starting a call, creating a reminder,
sending mail or changing a task/event affects the connected services.
