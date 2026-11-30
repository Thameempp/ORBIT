# Orbit — Actual Workflow

## 1. Project Overview

Orbit is a **single-owner personal AI assistant** that runs a LiveKit voice agent connected to Gmail, Google Tasks, Google Calendar, and GitHub. Users can talk to Orbit through the browser or receive automated outbound phone calls when reminders are due. All AI routing runs directly to provider APIs — LiveKit Inference is explicitly disabled.

---

## 2. Tech Stack

| Layer | Technology |
|---|---|
| Frontend | React + Vite (TypeScript) |
| Backend | Python + FastAPI |
| Database | SQLite (multiple separate `.sqlite3` files) |
| Scheduler | APScheduler / asyncio background task |
| LLM | Google Gemini (direct API, `gemini-3.5-flash-lite` default + fallback chain) |
| STT | ElevenLabs `scribe_v2_realtime` (default) or Deepgram |
| TTS | Cartesia `sonic-3.5` with phrase streaming (default) or ElevenLabs |
| VAD | Silero (local) |
| Voice sessions | LiveKit Agents |
| Outbound calls | LiveKit SIP → Twilio Elastic SIP Trunk |
| Email / Tasks / Calendar | Google APIs (OAuth 2.0) |
| Code context | GitHub App (read-only OAuth) |

---

## 3. System Architecture

```mermaid
flowchart TD
    U[User] --> FE[React Frontend]
    FE -->|Auth cookie| API[FastAPI Backend]

    API --> LK[LiveKit — room + agent dispatch]
    API --> GAPIS[Google APIs]
    API --> GH[GitHub App API]

    GAPIS --> GMAIL[Gmail]
    GAPIS --> GTASKS[Google Tasks]
    GAPIS --> GCAL[Google Calendar]

    SCHED[AutomationMonitor — asyncio task] -->|every 10s| POLL{Poll Gmail + Tasks + Calendar}
    POLL -->|notifications batched| CALL[Place outbound SIP call]
    CALL --> LK

    FE -->|browser voice| LK
    LK -->|agent job| WORKER[orbit-agent worker process]

    WORKER --> GEMINI[Google Gemini — direct API]
    WORKER --> CARTESIA[Cartesia TTS]
    WORKER --> EL[ElevenLabs STT]
    WORKER --> VAD[Silero VAD]
    WORKER --> TOOLS[Voice tools → API]
    TOOLS --> GAPIS
    TOOLS --> GH
    TOOLS --> DB[(SQLite DBs)]
```

---

## 4. Database Files

Orbit uses **four separate SQLite databases**, not a single DB:

| File | Contents |
|---|---|
| `var/conversations.sqlite3` | Voice sessions, full transcripts, tool activity events, conversation memory, voice errors |
| `var/automation.sqlite3` | Reminders, automation notifications, dispatch batches, reminder audit log |
| `var/sip_calls.sqlite3` | Outbound call sessions (status, SIP participant ID, greeting, reminder context) |
| `var/twilio_calls.sqlite3` | Twilio trial call SIDs and signed webhook status |
| `var/github/connection.sqlite3` | Encrypted GitHub OAuth tokens |

### Key schemas

**`outbound_sessions`** (`sip_calls.sqlite3`):
`session_id`, `status`, `room_name`, `phone_number`, `sip_call_id`, `reminder_context`, `greeting`, `answered_at`

**`voice_messages`** (`conversations.sqlite3`):
`id`, `conversation_id`, `session_id`, `role`, `content`, `created`, `interrupted`, `provisional`

**`voice_saved_activities`** (`conversations.sqlite3`):
`id`, `conversation_id`, `session_id`, `event` (JSON), `created`

---

## 5. Workflows

### 5.1 Browser Voice Session

```mermaid
sequenceDiagram
    participant User
    participant FE as React Frontend
    participant API as FastAPI
    participant LK as LiveKit
    participant W as orbit-agent worker
    participant Gemini as Google Gemini
    participant Cartesia as Cartesia TTS
    participant EL as ElevenLabs STT

    User->>FE: Click "Talk to Orbit"
    FE->>API: POST /api/v1/voice/sessions
    API->>LK: Create room + agent dispatch JWT
    API-->>FE: {url, token, room_name, max_duration: 600s}
    FE->>LK: Join room (mic → audio track)
    LK->>W: Dispatch orbit-agent job
    W->>W: Load Gemini + Cartesia + ElevenLabs + Silero VAD
    W->>W: Restore conversation memory (last 16 msgs, 12k chars)
    W->>FE: Greeting audio (via ConversationGreeting logic)

    loop Conversation (up to 600s)
        User->>LK: Speak
        LK->>EL: Stream audio → STT
        EL-->>W: Transcript
        W->>Gemini: Process + tool calls
        Gemini-->>W: Response + actions
        W->>API: Execute tool (Gmail / Tasks / Calendar / Reminders / GitHub)
        API-->>W: Result
        W->>Cartesia: Text → streaming phrase audio
        Cartesia-->>FE: Audio playback
        W->>FE: Tool activity event (orbit.activity data channel)
    end

    User->>FE: End session
    FE->>API: DELETE /api/v1/voice/sessions/{id}
    API->>LK: Delete room
    W->>W: Save transcript + retention policy
```

**Greeting logic** (`ConversationGreeting`): first visit → full intro; returning after 15 min idle → brief re-greeting; continuing same session → no greeting (`DeferredOpening` cancels if user speaks first).

**Ambient noise detection**: 45-second RMS window; if persistent background noise above threshold is detected, agent says one "I'm picking up background sound. Would you like me to keep things brief?" and stops checking.

### 5.2 Outbound SIP Call (Manual or Automation-Triggered)

```mermaid
sequenceDiagram
    participant TRIGGER as Trigger (manual / AutomationMonitor)
    participant API as FastAPI
    participant DB as sip_calls.sqlite3
    participant LK as LiveKit API
    participant W as orbit-agent worker
    participant TW as Twilio Elastic SIP
    participant Phone as User's Phone

    TRIGGER->>API: POST /api/v1/outbound-calls {phone_number, greeting}
    API->>API: Validate E.164, check Twilio verification (trial mode)
    API->>DB: Write session (status=pending, idempotency key)
    API->>LK: create_dispatch(orbit-agent, metadata={direction:outbound, session_id, phone_number})
    LK->>W: Dispatch worker
    W->>DB: Claim session (dedup: only first worker acts)
    W->>LK: ctx.api.sip.create_sip_participant()
    LK->>TW: Twilio Elastic SIP → outbound call
    TW->>Phone: Phone rings
    Phone-->>TW: Answer
    TW-->>LK: SIP participant status = "active"
    W->>W: Load tools (Google tools if owner phone), inject reminder context
    W->>Phone: Speak greeting → full voice conversation
    Phone->>W: User responds
    W->>API: Tool calls (complete task, snooze reminder, etc.)
    W->>Phone: EndCallTool — polite goodbye
    W->>DB: Session → "completed"
    TW->>API: POST /api/voice/twilio/status (signed webhook)
    API->>DB: Update twilio_calls record
```

### 5.3 Automation Monitor — Google Polling

The `AutomationMonitor` runs as an `asyncio.Task` inside the FastAPI lifespan (enabled by `ORBIT_AUTOMATION_ENABLED=true`).

```mermaid
flowchart TD
    START[Every 10s — ORBIT_AUTOMATION_POLL_SECONDS] --> GMAIL[Gmail: new messages since cursor]
    START --> TASKS[Google Tasks: scan all lists for due/overdue]
    START --> CAL[Calendar: scan next 24h, 15-min lead time]

    GMAIL -->|new message| ENQUEUE[Enqueue new_email notification]
    TASKS -->|due task| ENQUEUE2[Enqueue task_due notification]
    CAL -->|upcoming event| ENQUEUE3[Enqueue calendar_due notification]

    ENQUEUE --> VERIFY[Re-fetch from Google — verify still relevant]
    ENQUEUE2 --> VERIFY
    ENQUEUE3 --> VERIFY

    VERIFY -->|confirmed| BATCH[Batch up to 3 notifications]
    BATCH --> CALL[POST /api/v1/outbound-calls → owner phone]
    CALL --> AGENT[orbit-agent: speaks update, takes actions]
```

**During automation call**: agent greets with "Hi, it's Orbit. Have you got a moment for a quick update?" and has access to all Google tools + the notification payload (email subject, task title, event name). User can say "complete the task", "snooze 30 minutes", etc. Automation can be paused from the workspace header without restarting the server.

### 5.4 Conversation Memory

Every voice session automatically:
- **Saves transcripts** in real-time to `conversations.sqlite3` via `attach_saved_transcription` (STT finals and committed messages).
- **Saves tool activities** to `voice_saved_activities` (email listed, task created, reminder set, etc.).
- **Applies retention policy**: sessions shorter than `min_seconds` or `min_user_messages` are pruned.

Memory is **restored** at session start: last 16 messages (up to 12k chars) from the active conversation are injected into the LLM context. Users can browse past conversations and switch the active one from the `VoiceSessions` panel.

### 5.5 GitHub Integration

```mermaid
flowchart LR
    USER[User] -->|Connections page| OAUTH[GitHub App OAuth]
    OAUTH --> DB[Encrypted token in connection.sqlite3]
    USER -->|Voice: ask about issues/PRs| TOOLS[Voice tools]
    USER -->|Workspace: GitHub pages| API[/api/v1/github/*]
    TOOLS --> API
    API --> GH[GitHub API — repos, issues, PRs, file contents]
    GH -->|fuzzy search, 12s budget| RESULTS[Results to LLM or UI]
```

GitHub access is **read-only** via GitHub App OAuth. Tools: `get_github_issues`, `get_github_prs`, repo/file search with fuzzy matching across all installations (12-second / 20-API-call budget).

---

## 6. Voice Agent Tools

All tools available to Gemini during any voice session:

| Category | Tool | Action |
|---|---|---|
| **Reminders** | `get_reminders` | List pending reminders |
| | `create_reminder` | Create a local reminder |
| | `snooze_reminder` | Snooze by N minutes |
| | `mark_reminder_done` | Complete a reminder |
| **Gmail** | `search_email` / `get_emails` | Search or list inbox |
| | `read_email` | Read a full email body |
| | `send_email` | Send via Gmail API |
| | `create_draft` | Create Gmail draft |
| **Google Tasks** | `get_tasks` | List Google Tasks (all lists) |
| | `create_task` | Create a task |
| | `update_task` | Update title/notes/due |
| | `complete_task` | Mark task done |
| | `move_task` | Move between task lists |
| **Google Calendar** | `get_calendar_events` | List upcoming events |
| | `create_event` | Create a calendar event |
| | `update_event` | Update an event |
| **GitHub** | `get_github_issues` | List GitHub issues |
| | `get_github_prs` | List pull requests |
| | `search_repositories` | Fuzzy search repos |
| | `get_file_contents` | Read a file from a repo |
| **Memory** | `search_conversations` | Search past transcripts |
| | `read_conversation` | Read a past session |
| **Utility** | `repair_connection` | Refresh Google/GitHub credentials |
| | `end_call` (`EndCallTool`) | Politely hang up |
| **Interview** | `start_interview` | Activate mock interview mode |
| | `prepare_interview_question` | Queue next question |
| | `finish_interview` | End interview mode |

---

## 7. API Routes

### Auth
| Method | Path | Description |
|---|---|---|
| GET | `/api/v1/session` | Check HMAC-signed cookie validity |
| POST | `/api/v1/session` | Login with `ORBIT_API_TOKEN`, issues httponly cookie |
| DELETE | `/api/v1/session` | Logout |

### Voice
| Method | Path | Description |
|---|---|---|
| POST | `/api/v1/voice/sessions` | Create LiveKit room + JWT for browser voice |
| DELETE | `/api/v1/voice/sessions/{id}` | Close room, end session |
| GET | `/api/v1/voice/sessions/{id}` | Get session / provider error |
| GET | `/api/v1/voice/conversations` | List retained conversations |
| GET | `/api/v1/voice/conversations/current` | Current conversation (last 60 msgs + 500 activities) |
| POST | `/api/v1/voice/conversations` | Create new conversation |
| POST | `/api/v1/voice/conversations/{id}/activate` | Switch active conversation |
| GET | `/api/v1/voice/conversations/{id}/transcript` | Full paginated transcript |

### Outbound Calls
| Method | Path | Description |
|---|---|---|
| POST | `/api/v1/outbound-calls` | Initiate outbound SIP call (requires `Idempotency-Key`) |
| GET | `/api/v1/outbound-calls` | List past call sessions |
| GET | `/api/v1/outbound-calls/{id}` | Single call status |
| POST | `/api/v1/phone-verifications/status` | Check Twilio number verification (trial mode) |

### Google Workspace
| Method | Path | Description |
|---|---|---|
| GET | `/api/v1/google/status` | Gmail + Tasks + Calendar connectivity |
| GET | `/api/v1/google/emails` | List Gmail (query support) |
| GET | `/api/v1/google/emails/{id}` | Read full email (MIME parsed) |
| POST | `/api/v1/google/emails/drafts` | Create Gmail draft |
| POST | `/api/v1/google/emails/send` | Send email |
| GET/POST/PUT | `/api/v1/google/tasks` | List / create / update Google Tasks |
| POST | `/api/v1/google/tasks/{id}/complete` | Mark task done |
| GET/POST/PUT | `/api/v1/google/calendar/events` | List / create / update calendar events |
| GET | `/api/v1/google/oauth/...` | OAuth2 flow (start + callback) |

### Reminders
| Method | Path | Description |
|---|---|---|
| GET | `/api/v1/reminders` | List/search reminders |
| POST | `/api/v1/reminders` | Create reminder |
| PATCH | `/api/v1/reminders/{id}` | Update |
| POST | `/api/v1/reminders/{id}/snooze` | Snooze |
| POST | `/api/v1/reminders/{id}/complete` | Complete |
| POST | `/api/v1/reminders/{id}/cancel` | Cancel |
| GET | `/api/v1/reminders/{id}/history` | Full audit log |

### GitHub
| Method | Path | Description |
|---|---|---|
| GET | `/api/v1/github/status` | Connection status |
| POST | `/api/v1/github/oauth/start` | Begin OAuth, returns authorization URL |
| GET | `/api/v1/github/oauth/callback` | OAuth callback, stores encrypted token |
| DELETE | `/api/v1/github/connection` | Revoke |
| GET | `/api/v1/github/repositories` | List repos |
| GET | `/api/v1/github/repositories/search` | Fuzzy search repos |
| GET | `/api/v1/github/repos/{owner}/{repo}/issues` | Issues |
| GET | `/api/v1/github/repos/{owner}/{repo}/pulls` | PRs |
| GET | `/api/v1/github/repos/{owner}/{repo}/contents` | File content (up to 200KB) |

### Automation & Workspace
| Method | Path | Description |
|---|---|---|
| GET | `/api/v1/automation/status` | Monitor heartbeat + dispatch state |
| POST | `/api/v1/automation/pause` | Pause or resume automatic calls |
| GET | `/api/v1/workspace` | Dashboard summary (reminders, calls, automation, model names) |
| POST | `/api/v1/connections/repair` | Refresh credentials + verify all services |

### Twilio Webhooks
| Method | Path | Description |
|---|---|---|
| POST | `/api/voice/twilio/status` | HMAC-signed status callback, updates trial call state |
| GET | `/api/voice/twilio/capabilities` | Trial mode vs. full SIP mode flag |

---

## 8. Frontend Pages

| Route | Page | Description |
|---|---|---|
| `#/home` or `#/voice` | Browser Voice | Full-screen voice interface: push-to-talk / hands-free, real-time captions, tool activity feed, session history panel, interview mode toggle |
| `#/overview` | Overview | Today's summary: upcoming reminders, recent calls, automation toggle, "Talk to Orbit" button |
| `#/reminders` | Reminders | Filter tabs (Upcoming / All / Completed), search, inline complete/snooze/edit |
| `#/inbox` | Inbox | Gmail inbox with query filter, paginated, email reader modal |
| `#/calendar` | Calendar | Calendar events, week navigation, create/edit events |
| `#/tasks` | Tasks | Google Task lists, expand/collapse, create/complete/move tasks |
| `#/calls` | Calls | Outbound call history, status, detail modal |
| `#/connections` | Connections | Google OAuth status (Gmail / Tasks / Calendar individually), GitHub App OAuth, ConnectionRepair button |
| `#/settings` | Settings | Logout, workspace info |

**Global UI features:**
- `AutomationControl` strip in topbar — live status dot + pause/resume toggle
- `BrowserVoice` dialog available from any page
- `SearchDialog` (⌘K) — searches reminders by title/notes
- `VoiceSphere` — animated particle sphere reacts to mic and playback audio levels (Web Audio `AnalyserNode`)
- `VoiceActivities` — real-time sidebar of tool events (email listed, task created, event found, etc.) sent over LiveKit `orbit.activity` data channel
- `VoiceSessions` — browse and switch between past saved conversations

---

## 9. LLM / STT / TTS Configuration

### LLM — Google Gemini (direct API)
- Primary: `google/gemini-3.5-flash-lite` (configurable via `LIVEKIT_LLM_MODEL`)
- Fallback chain: up to 2 fallback Gemini models (`ORBIT_LLM_FALLBACK_MODELS`) — session **sticks to the working model**, no background recovery probes
- Thinking budget: `0` for Gemini 2.5 models; `minimal` for others
- `ORBIT_AI_ROUTING=direct` required — LiveKit Inference is explicitly blocked

### TTS — Cartesia (default)
- Model: `sonic-3.5`, configurable voice ID
- **Custom phrase streaming**: `StreamingPhraseTokenizer` emits 24-char first chunk, then 64-char chunks (max 180ms delay). One Cartesia synthesis context kept open — avoids sentence-completion latency.
- Alternative: ElevenLabs (`ORBIT_TTS_PROVIDER=elevenlabs`)

### STT — ElevenLabs (default)
- Model: `scribe_v2_realtime`
- Keyterms: `Orbit, Gmail, Google Tasks, Google Calendar, snooze, reminder`
- Alternative: Deepgram

### VAD — Silero (local)
- Threshold: `ORBIT_VAD_THRESHOLD=0.6`
- Min speech: `0.18s`, min silence: `0.4s`

