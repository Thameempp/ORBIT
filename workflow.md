
# ORBIT — Complete MVP Workflow

## 1. Project Overview

ORBIT is an AI-powered personal assistant that extracts tasks from user instructions and emails, stores them, schedules personalized reminders, makes automated phone calls, and updates tasks based on the user's responses.

## 2. Tech Stack

- **Frontend:** React + Vite
- **Backend:** Python + FastAPI
- **Database:** PostgreSQL
- **LLM:** Task extraction, reasoning, and tool calling
- **Email:** Gmail API
- **Scheduler:** AWS EventBridge Scheduler
- **Telephony:** Twilio
- **Voice Agent:** LiveKit Agents
- **STT:** Deepgram (Speech-to-Text)
- **TTS:** ElevenLabs (Text-to-Speech)

## 3. Complete Workflow

### Step 1: Task Input

The user can:
- Create a task manually through the frontend.
- Give a natural-language instruction.
- Receive an email containing a task, deadline, or commitment.

### Step 2: Task Extraction

The LLM processes the input and extracts:

- Task title and description
- Deadline and time
- Priority
- Task category
- Required actions
- Relevant email information

The backend validates the extracted data before saving it.

### Step 3: Database Storage

FastAPI stores the task in PostgreSQL.

Example task fields:

- `id`
- `user_id`
- `title`
- `description`
- `deadline`
- `priority`
- `status`
- `reminder_at`
- `source`
- `created_at`
- `updated_at`

### Step 4: Reminder Scheduling

After saving the task:

1. FastAPI calculates the reminder time.
2. The backend creates a scheduled event in AWS EventBridge Scheduler.
3. EventBridge triggers the reminder workflow at the scheduled time.
4. The backend checks whether the task is still pending and whether a reminder is appropriate.

EventBridge is a managed scheduler, not a continuously running listener.

### Step 5: Automated Phone Call

When a reminder is due:

1. The backend retrieves the relevant task.
2. Twilio initiates an outbound phone call.
3. The call is connected to the LiveKit voice agent.
4. The agent loads the task context and starts the conversation.

### Step 6: Voice Conversation

The conversation uses:

- **LiveKit:** Manages the real-time voice-agent session.
- **Deepgram STT:** Converts the user's speech into text.
- **LLM:** Understands the response and determines the next action.
- **ElevenLabs TTS:** Converts the agent's response into speech.
- **Twilio:** Carries the telephone conversation.

Example:

Agent: "You have an assignment due tomorrow. Have you completed it?"

User: "Not yet. I'll finish it tonight."

The LLM interprets the response and chooses an appropriate action.

### Step 7: Execute Actions

Depending on the user's response, the agent can:

- Mark a task as completed.
- Reschedule a reminder.
- Update task status or notes.
- Create a follow-up reminder.
- Draft or send an email through Gmail, when authorized.
- End the call when the conversation is complete.

The backend validates each action before executing it.

### Step 8: Update Database

FastAPI updates PostgreSQL with:

- New task status
- Updated deadline or reminder time
- User response summary
- Call outcome
- Next scheduled action

If the reminder changes, the old schedule must be updated or cancelled and the new schedule created.

### Step 9: Complete the Workflow

The frontend displays the latest task status.

If the task is completed, unnecessary reminders are cancelled. If it remains pending, ORBIT can schedule another reminder according to the user's preferences.

---

## 4. Main System Architecture

```mermaid
flowchart TD
    U[User] --> UI[React Frontend]
    E[Gmail] --> G[Gmail Integration]

    UI --> API[FastAPI Backend]
    G --> API

    API --> LLM[LLM Task Extraction]
    LLM --> V[Validate Task Data]
    V --> DB[(PostgreSQL)]

    DB --> SCH[Create or Update Schedule]
    SCH --> AWS[AWS EventBridge Scheduler]

    AWS --> TR[Reminder Trigger]
    TR --> API
    API --> CHECK{Task Pending?}

    CHECK -->|Yes| TW[Twilio Outbound Call]
    CHECK -->|No| STOP[Skip Reminder]

    TW --> LK[LiveKit Voice Agent]
    LK <--> DG[Deepgram STT]
    LK <--> MODEL[LLM Conversation and Tool Calling]
    MODEL <--> EL[ElevenLabs TTS]

    MODEL --> ACT[Validate and Execute Action]
    ACT --> DB
    ACT --> MAIL[Gmail Actions]

    DB --> UI
```

## 5. Voice Conversation Flow

```mermaid
sequenceDiagram
    participant AWS as EventBridge
    participant API as FastAPI
    participant DB as PostgreSQL
    participant TW as Twilio
    participant LK as LiveKit Agent
    participant DG as Deepgram
    participant LLM as LLM
    participant EL as ElevenLabs

    AWS->>API: Trigger reminder
    API->>DB: Check task status
    DB-->>API: Pending task
    API->>TW: Initiate outbound call
    TW->>LK: Connect voice session

    LK->>EL: Generate spoken reminder
    EL-->>LK: Audio response
    LK-->>TW: Play reminder to user

    TW-->>LK: User audio
    LK->>DG: Transcribe speech
    DG-->>LK: Recognized text
    LK->>LLM: Interpret user response
    LLM-->>LK: Response and proposed action
    LK->>EL: Generate spoken reply
    EL-->>LK: Audio response
    LK-->>TW: Play reply

    LLM->>API: Request authorized task action
    API->>DB: Update task or schedule
    DB-->>API: Updated record
    API-->>LK: Action result
    LK->>EL: Confirm result to user
```

## 6. Task Lifecycle

```mermaid
stateDiagram-v2
    [*] --> Created
    Created --> Pending: Validated and saved
    Pending --> ReminderScheduled: Schedule created
    ReminderScheduled --> CallInProgress: Reminder triggered
    CallInProgress --> Completed: User confirms completion
    CallInProgress --> Pending: Still working
    CallInProgress --> Rescheduled: New deadline agreed
    Rescheduled --> ReminderScheduled: New schedule created
    Pending --> Cancelled: User cancels task
    ReminderScheduled --> Cancelled: User cancels task
    Completed --> [*]
    Cancelled --> [*]
```

## 7. Minimal Backend Responsibilities

| Module | Responsibility |
|---|---|
| `main.py` | Start FastAPI |
| `routes/tasks.py` | Create, list, and update tasks |
| `routes/emails.py` | Process incoming email events |
| `services/llm.py` | Extract tasks and interpret responses |
| `services/gmail.py` | Read emails and perform authorized email actions |
| `services/scheduler.py` | Create, update, and cancel scheduled reminders |
| `services/calls.py` | Initiate outbound calls through Twilio |
| `voice/agent.py` | Run the LiveKit voice agent |
| `models.py` | Define database tables |
| `database.py` | Manage PostgreSQL connections |

## 8. Important MVP Rules

1. Validate all LLM-extracted data before storing it.
2. Never schedule a reminder without a valid user, task, and reminder time.
3. Recheck task status before making a call.
4. Prevent duplicate calls using idempotency checks.
5. Authenticate and verify incoming Twilio webhooks.
6. Validate tool calls before changing tasks or sending emails.
7. Handle missed calls, retries, timeouts, and failed integrations.
8. Respect user consent, calling preferences, and quiet hours.
9. Store call outcomes and task changes for auditing.
10. Keep API keys in environment variables or a secrets manager.

## 9. Recommended Implementation Order

1. Task CRUD + PostgreSQL
2. LLM task extraction
3. Gmail integration
4. AWS EventBridge scheduling
5. Twilio outbound calls
6. LiveKit voice agent
7. Deepgram STT + ElevenLabs TTS
8. LLM tool calling and task updates
9. Error handling, authentication, and deployment

**Core workflow:**

User Input / Gmail → LLM Extraction → FastAPI → PostgreSQL → AWS Scheduler → Twilio Call → LiveKit Conversation → LLM Action → Database / Gmail Update
