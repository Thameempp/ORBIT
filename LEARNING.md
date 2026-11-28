# 🛸 ORBIT — Complete Learning Workflow

> A structured, phase-by-phase guide to understanding every layer of the ORBIT codebase — from the big picture down to individual modules.

---

## 📋 Table of Contents

1. [Project Overview](#1-project-overview)
2. [Architecture Map](#2-architecture-map)
3. [Phase 1 — Environment & Entry Points](#phase-1--environment--entry-points)
4. [Phase 2 — Backend Core (FastAPI)](#phase-2--backend-core-fastapi)
5. [Phase 3 — Voice Pipeline](#phase-3--voice-pipeline)
6. [Phase 4 — Google & GitHub Integrations](#phase-4--google--github-integrations)
7. [Phase 5 — Automation & Scheduler](#phase-5--automation--scheduler)
8. [Phase 6 — Reminders & Data Layer](#phase-6--reminders--data-layer)
9. [Phase 7 — Frontend (React + TypeScript)](#phase-7--frontend-react--typescript)
10. [Phase 8 — Tests](#phase-8--tests)
11. [Learning Checkpoints](#learning-checkpoints)
12. [Key Concepts Glossary](#key-concepts-glossary)

---

## 1. Project Overview

**ORBIT** is a personal AI voice assistant. It connects your Gmail, Google Tasks, Google Calendar, and GitHub through natural voice conversations — both in-browser and over real phone calls via SIP/Twilio. It proactively monitors your Google data and calls you when something needs attention.

### Core Capabilities

| Capability | How it works |
|---|---|
| Browser voice chat | LiveKit WebRTC + React UI |
| Outbound phone calls | Twilio SIP → LiveKit agent |
| Gmail, Tasks, Calendar | Google OAuth + REST APIs |
| GitHub browsing | PAT-based GitHub API |
| Proactive reminders | Background scheduler polls Google, dispatches SIP calls |
| Conversation memory | SQLite-backed transcript search |
| Gemini LLM | Direct Google GenAI API (not via LiveKit cloud) |
| STT | Deepgram or ElevenLabs Scribe |
| TTS | Cartesia (default) or ElevenLabs |

---

## 2. Architecture Map

```
┌──────────────────────────────────────────────────────────┐
│                     ORBIT SYSTEM                         │
│                                                          │
│  ┌─────────────┐        ┌─────────────────────────────┐  │
│  │  React SPA  │◄──────►│      FastAPI Backend         │  │
│  │ (TypeScript)│  HTTP  │        (main.py)             │  │
│  │  Vite build │        │                             │  │
│  └──────┬──────┘        │  Routes: calls, google,     │  │
│         │               │  reminders, voice, github,  │  │
│         │ WebRTC        │  workspace, automation       │  │
│         │ (LiveKit)     └────────────┬────────────────┘  │
│         │                           │                    │
│  ┌──────▼──────────────┐   ┌────────▼──────────────────┐ │
│  │  LiveKit Voice      │   │   Services Layer           │ │
│  │  Agent Worker       │   │                            │ │
│  │  (voice/agent.py)   │   │  gmail, google_tasks,      │ │
│  │                     │   │  google_calendar, github,  │ │
│  │  STT → LLM → TTS    │   │  reminders, conversations, │ │
│  │  Deepgram/ElevenLabs│   │  scheduler, sip_calls      │ │
│  │  Gemini Flash       │   └────────────┬───────────────┘ │
│  │  Cartesia/ElevenLabs│                │                 │
│  └──────────────────────┘   ┌───────────▼──────────────┐  │
│                             │  SQLite Databases         │  │
│  ┌──────────────────────┐   │  - automation.sqlite3     │  │
│  │  Twilio SIP          │   │  - reminders              │  │
│  │  Outbound Phone Calls│   │  - conversation history   │  │
│  └──────────────────────┘   └──────────────────────────┘  │
└──────────────────────────────────────────────────────────┘
```

---

## Phase 1 — Environment & Entry Points

> **Goal:** Understand how the project is configured and starts up.

### 1.1 Read the READMEs first

Start here — read these files in order:

```
README.md                          ← Project overview & how to run
backend/AUTOMATION.md              ← Proactive calling system
backend/GOOGLE_SETUP.md            ← Google OAuth setup
backend/GITHUB_SETUP.md            ← GitHub integration
backend/SIP_SETUP.md               ← Twilio SIP phone call setup
backend/REMINDERS.md               ← Reminder system details
backend/CONVERSATION_MEMORY.md     ← How conversation memory works
backend/VOICE_TUNING.md            ← TTS/STT configuration
```

### 1.2 Understand the `.env` configuration

The entire system is configured via `backend/.env`. Key variables to understand:

| Variable | Purpose |
|---|---|
| `ORBIT_API_TOKEN` | Auth token for the web UI |
| `LIVEKIT_URL`, `LIVEKIT_API_KEY`, `LIVEKIT_API_SECRET` | LiveKit server connection |
| `GOOGLE_API_KEY` / `GEMINI_API_KEY` | Gemini LLM |
| `DEEPGRAM_API_KEY` | Speech-to-text |
| `CARTESIA_API_KEY` | Text-to-speech (default) |
| `ELEVEN_API_KEY` | ElevenLabs TTS (alternative) |
| `TWILIO_ACCOUNT_SID`, `TWILIO_AUTH_TOKEN`, `TWILIO_PHONE_NUMBER` | Phone calls |
| `ORBIT_AUTOMATION_ENABLED` | Turn on proactive Google monitoring |
| `GOOGLE_OWNER_PHONE_NUMBER` | Who to call for automated reminders |

### 1.3 Trace the startup sequence

**Backend startup** → `backend/main.py`
- FastAPI app is created
- `lifespan()` runs on startup — starts `AutomationMonitor` if enabled
- All routers are registered
- Frontend static files are served from `frontend/dist/`

**Voice worker startup** → `backend/voice/agent.py`
- Run separately: `python -m voice.agent dev`
- Registers with LiveKit as an agent worker
- Waits for jobs (browser sessions or SIP calls)

---

## Phase 2 — Backend Core (FastAPI)

> **Goal:** Understand the API structure and what each route module does.

### 2.1 File to study: `backend/main.py`

This is the entrypoint. Notice:
- How `lifespan` context manager handles startup/shutdown
- How routers are mounted with `app.include_router()`
- How the built React frontend is served as static files

### 2.2 Explore the Routes (`backend/routes/`)

Study each route file and understand what REST endpoints it exposes:

| File | Endpoints | Purpose |
|---|---|---|
| `voice.py` | `POST /api/voice/browser/connect` | Start a browser voice session |
| `calls.py` | `GET/POST /api/calls` | View & initiate phone calls |
| `google.py` | Gmail, Tasks, Calendar CRUD | Google data APIs |
| `google_oauth.py` | `/api/v1/google/connect`, `/callback` | Google OAuth flow |
| `reminders.py` | `GET/POST/PATCH /api/reminders` | Manage local reminders |
| `automation.py` | `GET/PATCH /api/automation` | Toggle automation on/off |
| `conversations.py` | `GET /api/conversations` | Conversation history |
| `github.py` | GitHub repos, issues, PRs | GitHub browsing via voice |
| `workspace.py` | `GET /api/workspace` | Workspace summary data |
| `session.py` | `GET /api/session` | Auth session check |

### 2.3 Understand the data models

**`backend/models.py`** — SQLite row-level data (Reminder states, delivery states)  
**`backend/schemas.py`** — Pydantic models for API request validation  
**`backend/database.py`** — SQLite connection helper with context manager  

Key reminder lifecycle states to understand:
```
scheduled → connecting → in_call → notified → completed
                                 ↘ failed / uncertain / expired / canceled
```

---

## Phase 3 — Voice Pipeline

> **Goal:** Understand how a voice conversation flows from microphone input to spoken response.

### 3.1 The Voice Flow (End-to-End)

```
User speaks → Microphone → LiveKit WebRTC room
                                    ↓
                            STT (Deepgram / ElevenLabs Scribe)
                                    ↓
                     voice/agent.py (LiveKit Agent)
                                    ↓
                    Gemini Flash LLM + Tool Calls
                                    ↓
                     TTS (Cartesia / ElevenLabs)
                                    ↓
                        Audio back to user's speaker
```

### 3.2 Core Voice Files — Study in this order

| File | What to learn |
|---|---|
| `voice/providers.py` | How STT/TTS/LLM providers are selected from env config |
| `voice/llm.py` | `DirectGeminiStream` — how Gemini is called, fallback logic |
| `voice/agent.py` | The main LiveKit agent — job entry point, session setup |
| `voice/browser.py` | Browser-specific session setup (web UI voice) |
| `voice/outbound.py` | Outbound phone call setup (Twilio SIP) |
| `voice/telephony.py` | SIP dispatch options |

### 3.3 Voice Behavior Modules

These modules plug behaviors into the voice agent session:

| File | Purpose |
|---|---|
| `voice/opening.py` | Greeting logic — what ORBIT says at the start of a call |
| `voice/ending.py` | End-call tools — lets AI hang up gracefully |
| `voice/memory.py` | Load/save conversation transcripts across sessions |
| `voice/continuation.py` | Resume long responses split across turns |
| `voice/ambience.py` | Background ambient check-in sounds |
| `voice/activity.py` | Publish tool-call activity to the UI panel |
| `voice/discovery.py` | Help the AI discover what tools are available |
| `voice/budget.py` | Limit conversation history token size |
| `voice/latency.py` | Log first-response latency |
| `voice/errors.py` | Handle browser voice errors gracefully |
| `voice/speech.py` | STT settings and credential refresh |
| `voice/streaming.py` | Phrase tokenizer for low-latency TTS streaming |
| `voice/transcription.py` | Print transcription to terminal (dev mode) |

### 3.4 Voice Tools (what the LLM can do during a call)

| File | Tools provided to LLM |
|---|---|
| `voice/google_tools.py` | Read email, tasks, calendar; create/update/move tasks; create events; create reminders |
| `voice/github_tools.py` | List repos, issues, pull requests |
| `voice/memory.py` | Search conversation history, read saved messages |
| `voice/ending.py` | Hang up the call |

**Key concept:** The LLM receives `@function_tool` decorated methods as callable tools. Study the `GOOGLE_INSTRUCTIONS` string in `voice/google_tools.py` — this is the system prompt fragment that tells Gemini how to behave with Google data.

---

## Phase 4 — Google & GitHub Integrations

> **Goal:** Understand how ORBIT talks to external services.

### 4.1 Google OAuth Flow

```
User clicks "Connect Google" in UI
        ↓
backend/routes/google_oauth.py → /api/v1/google/connect
        ↓
Google OAuth consent screen (browser redirect)
        ↓
/api/v1/google/callback → token saved to backend/var/google/
        ↓
services/google_auth.py loads credentials for all API calls
```

Files to study:
- `services/google_auth.py` — `GoogleSettings`, credential loading
- `services/google_client.py` — `GoogleClient` base HTTP client
- `services/google_oauth.py` — Token refresh logic

### 4.2 Google Service Layer

Each Google service wraps the REST API:

| File | Wraps |
|---|---|
| `services/gmail.py` | Gmail API — list, read, send, draft |
| `services/google_tasks.py` | Tasks API — list, search, create, update, move |
| `services/google_calendar.py` | Calendar API — list events, create, update |

### 4.3 GitHub Integration

- `services/github_auth.py` — PAT (Personal Access Token) auth
- `services/github.py` — API calls for repos, issues, PRs
- `voice/github_tools.py` — Wraps github service as LLM tools
- `routes/github.py` — REST endpoints for the UI

---

## Phase 5 — Automation & Scheduler

> **Goal:** Understand the proactive calling system — the most unique part of ORBIT.

### 5.1 How Automation Works

```
FastAPI starts → lifespan() → AutomationMonitor.run() (async loop)
                                        ↓
                              Every 10 seconds: poll Google
                                        ↓
                   ┌────────────────────┼────────────────────┐
                   ↓                    ↓                    ↓
              New emails          Tasks due today      Calendar events
                   ↓                    ↓              in next 15 min
                   └────────────────────┘
                                        ↓
                             Create reminder in SQLite
                                        ↓
                             initiate_sip_call() via Twilio
                                        ↓
                         LiveKit agent picks up → calls your phone
```

### 5.2 Files to study in order

1. **`services/scheduler.py`** — `AutomationMonitor` class — the main polling loop
   - `AutomationSettings.from_env()` — how it reads config
   - `AutomationMonitor.run()` — the async polling loop
   - Trigger conditions for email, tasks, calendar

2. **`services/automation_store.py`** — Tracks which Google items have already triggered calls (deduplication)

3. **`services/sip_calls.py`** — `initiate_sip_call()` — places a Twilio SIP call

4. **`services/outbound_store.py`** — Tracks pending outbound calls

5. **`services/reminders.py`** — CRUD for the reminder database

6. **`services/call_store.py`** — Tracks active call state

### 5.3 Automation Triggers (from `AUTOMATION.md`)

| Event | When ORBIT calls you |
|---|---|
| New email in inbox | Immediately on next poll |
| New Google task created | Immediately |
| Calendar event | 15 minutes before start |
| All-day calendar event | 9 AM on the event date |
| Overdue task | Daily at 9 AM until completed |

---

## Phase 6 — Reminders & Data Layer

> **Goal:** Understand how data is stored and queried.

### 6.1 SQLite Databases

ORBIT uses SQLite (not PostgreSQL). There are two main databases:

| Database | Path | Purpose |
|---|---|---|
| `automation.sqlite3` | `backend/var/automation.sqlite3` | Reminder records + automation state |
| `twilio_calls.sqlite3` | `backend/var/twilio_calls.sqlite3` | Twilio call state tracking |

### 6.2 Database Helper

**`backend/database.py`** — `Database` class
- Context manager pattern: `with db.connection() as conn:`
- `Database.audit()` — appends to `reminder_history` table for audit trail

### 6.3 Reminder Lifecycle

Study `backend/models.py` for the full state machine:

```
scheduled
    ↓
connecting     (SIP call being placed)
    ↓
in_call        (user answered)
    ↓
notified       (agent delivered the reminder)
    ↓
completed      (user confirmed / task done)
```

Failure paths: `failed`, `uncertain` (call dropped), `expired`, `canceled`

### 6.4 Conversation Memory

- `services/conversations.py` — `ConversationStore` — saves transcripts
- `services/conversation_retention.py` — `SessionMemory` — manages what to keep
- `services/search_matching.py` — Full-text search across saved conversations

Read `backend/CONVERSATION_MEMORY.md` for the full policy.

---

## Phase 7 — Frontend (React + TypeScript)

> **Goal:** Understand the web UI structure.

### 7.1 Tech Stack

| Tool | Purpose |
|---|---|
| React 19 | UI framework |
| TypeScript | Type safety |
| Vite | Build tool |
| TanStack Query | Server state / API data fetching |
| livekit-client | WebRTC voice sessions |
| Luxon | Date/time formatting |
| Lucide React | Icon set |

### 7.2 Key Frontend Files — Study in this order

| File | Purpose |
|---|---|
| `src/main.tsx` | App entry point, router setup |
| `src/App.tsx` | Root component — navigation, page routing, auth gate |
| `src/api.ts` | All API calls to the FastAPI backend |
| `src/types.ts` | TypeScript interfaces (Reminder, Call, Task, etc.) |
| `src/hooks.ts` | Custom hooks — `usePage`, `useGoogle`, `useWorkspace` |
| `src/pages.tsx` | Page components: Overview, Reminders, Calls, Connections, Settings |
| `src/google-pages.tsx` | Google-specific pages: Inbox, Calendar, Tasks |
| `src/forms.tsx` | Form components: ReminderForm, TaskForm, EventForm, CallForm |
| `src/components.tsx` | Shared UI components: Button, Modal, Spinner, Skeleton |
| `src/ui.tsx` | UIContext — modal state management |

### 7.3 Voice UI Files

| File | Purpose |
|---|---|
| `src/BrowserVoice.tsx` | Main browser voice session component (LiveKit room) |
| `src/VoiceSphere.tsx` | The animated particle sphere that reacts to microphone |
| `src/VoiceActivities.tsx` | Panel showing what the AI is doing (tool calls) |
| `src/VoiceSessions.tsx` | Past conversation list |
| `src/microphone-signal.ts` | Reads microphone frequency data for the sphere animation |
| `src/microphone-gate.ts` | Prevents accidental spacebar from triggering mic |
| `src/voice-activity.ts` | Parses activity events published by the voice agent |

### 7.4 Browser Voice Flow

```
User clicks VoiceSphere
        ↓
BrowserVoice.tsx → POST /api/voice/browser/connect
        ↓
Backend returns: { url, token, session_id }  (LiveKit credentials)
        ↓
livekit-client Room.connect(url, token)
        ↓
LiveKit agent (voice/agent.py) joins the room
        ↓
Two-way audio: microphone → agent → speaker
        ↓
VoiceActivities panel receives activity events via LiveKit data channel
```

---

## Phase 8 — Tests

> **Goal:** Use the test suite to verify your understanding of each module.

### 8.1 Running Tests

```sh
cd backend
.venv/bin/python -m pytest tests/ -v
```

### 8.2 Test File Map

| Test file | Tests what |
|---|---|
| `test_browser_voice.py` | Browser voice session connect/disconnect |
| `test_call_opening.py` | Call greeting behavior |
| `test_call_ending.py` | End-call tool and hangup |
| `test_automation.py` | AutomationMonitor polling and trigger logic |
| `test_reminders.py` | Reminder CRUD and state transitions |
| `test_conversation_memory.py` | Saving and searching transcripts |
| `test_conversation_retention.py` | Memory retention policy |
| `test_gemini_failover.py` | LLM fallback when primary model fails |
| `test_google.py` | Google API integration |
| `test_google_oauth.py` | OAuth token flow |
| `test_github.py` | GitHub API calls |
| `test_voice_activity.py` | Activity event publishing |
| `test_voice_budget.py` | History token budgeting |
| `test_voice_continuation.py` | Multi-turn response continuation |
| `test_voice_errors.py` | Error handling in voice sessions |
| `test_voice_input.py` | STT input processing |
| `test_streaming_voice.py` | TTS streaming phrase tokenizer |
| `test_sip.py` | SIP call dispatch |
| `test_twilio_provision.py` | Twilio number provisioning |
| `test_speech.py` | STT settings |
| `test_discovery.py` | Tool discovery instructions |
| `test_friendly_voice.py` | Friendliness instructions |
| `test_greeting_policy.py` | Greeting deduplication |
| `test_task_search.py` | Google Tasks search |
| `test_task_organization.py` | Task list management |
| `test_direct_google_routing.py` | LLM routing directly to Google (not LiveKit cloud) |
| `test_workspace.py` | Workspace API endpoint |
| `test_trial_calls.py` | Twilio trial template calls |

---

## Learning Checkpoints

Use these questions to test your understanding after each phase:

### Phase 1 ✅
- [ ] What does `ORBIT_AUTOMATION_ENABLED=true` do?
- [ ] Why are there two separate processes to run (FastAPI + voice worker)?
- [ ] Where does LiveKit fit — is it the LLM or the audio transport?

### Phase 2 ✅
- [ ] What happens when a user POSTs to `/api/voice/browser/connect`?
- [ ] How does the backend serve the React frontend?
- [ ] What Pydantic model validates a new reminder creation?

### Phase 3 ✅
- [ ] What is the full STT → LLM → TTS provider chain in a default setup?
- [ ] How does `voice/providers.py` decide between Cartesia and ElevenLabs?
- [ ] How does Gemini know what tools it has available?
- [ ] What is `HistoryBudget` and why does it exist?

### Phase 4 ✅
- [ ] Where are Google OAuth tokens stored after the user signs in?
- [ ] How does `GoogleClient` refresh expired tokens?
- [ ] What GitHub auth method does ORBIT use (OAuth or PAT)?

### Phase 5 ✅
- [ ] How does ORBIT know not to call you twice about the same email?
- [ ] What triggers an all-day calendar event reminder at 9 AM?
- [ ] What happens if the user doesn't answer the SIP call?

### Phase 6 ✅
- [ ] What is the difference between `ReminderStatus.notified` and `completed`?
- [ ] How does ORBIT search past conversations?
- [ ] How is an audit trail maintained for reminder changes?

### Phase 7 ✅
- [ ] How does the VoiceSphere particle animation respond to your voice?
- [ ] How does `BrowserVoice.tsx` get a LiveKit token?
- [ ] What is TanStack Query used for in the frontend?

### Phase 8 ✅
- [ ] Can you run a single test file in isolation?
- [ ] Can you trace a failing test back to the source module it's testing?

---

## Key Concepts Glossary

| Term | Definition |
|---|---|
| **LiveKit** | Real-time audio/video infrastructure. ORBIT uses it as the WebRTC transport for browser voice and as the agent framework. |
| **SIP** | Session Initiation Protocol — used by Twilio to place regular phone calls. ORBIT dials your phone number via SIP. |
| **LiveKit Agent** | A Python process that joins a LiveKit room and acts as the AI voice participant. |
| **VAD** | Voice Activity Detection — detects when you stop speaking so the AI knows when to respond. ORBIT uses `silero` (local, no cloud). |
| **STT** | Speech-to-Text — converts your voice to text. Options: Deepgram, ElevenLabs Scribe. |
| **TTS** | Text-to-Speech — converts the AI's text response to audio. Options: Cartesia (default), ElevenLabs. |
| **Gemini Flash** | Google's fast LLM used as ORBIT's brain. Called directly via Google GenAI API (not through LiveKit cloud inference). |
| **Function Tool** | A Python method decorated with `@function_tool` that the LLM can call during a conversation (e.g., `search_google_tasks`). |
| **Automation Monitor** | The background async task that polls Gmail, Tasks, and Calendar every 10 seconds and triggers calls. |
| **Reminder** | A local ORBIT record (SQLite) that schedules a phone call. Can be linked to a Google Task, email, or calendar event. |
| **Conversation Memory** | Saved transcripts stored in SQLite, searchable by the LLM across sessions using `search_conversation_memory`. |
| **TanStack Query** | React library for fetching, caching, and syncing server data. Used throughout the frontend. |
| **History Budget** | A token-count limit on how much conversation history is loaded into each session to control LLM costs. |
| **Direct Routing** | ORBIT calls Google's API directly (not through LiveKit-managed inference) to control billing. Set via `ORBIT_AI_ROUTING=direct`. |

---

> **Tip:** The best way to learn a system like this is to run it, break something intentionally, and trace the error through the logs. Start with browser voice → then automation → then phone calls.
