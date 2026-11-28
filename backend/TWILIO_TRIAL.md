# Twilio trial outbound calls

For the separate worker-dispatched LiveKit SIP path, see
[SIP_SETUP.md](SIP_SETUP.md). The account's Twilio trunk-management API denied
access during inspection; this does not establish runtime calling eligibility
through an existing LiveKit trunk. The template mode below remains independent.

## Verified limitation

Documentation checked on November 2, 2026:
[Try out Twilio Voice](https://www.twilio.com/docs/usage/trials/try-out-voice),
especially **Using the Voice API → Make a call** and **Custom TwiML during trial**.

The documentation says trial accounts support custom TwiML, including Say and
Gather, but its outbound Create a Call section requires one of four predefined
Voice template URLs. Support for the verbs does not establish permission to
start API-initiated outbound calls with an arbitrary Orbit webhook. These
sections do not clearly establish a supported custom outbound entry point.
This implementation follows the narrower outbound API restriction.

**The implemented calls run a Twilio trial demo. They do not run an Orbit
conversation.** No custom URL, inline TwiML, redirect workaround, media stream,
SIP, ConversationRelay, or LiveKit Connector is attempted. The old
TWILIO_TWIML_WEBHOOK_URL setting is deliberately ignored; no failure falls back to
it. Custom `greeting` arguments fail before any API call. There is no Gather/LLM
endpoint or conversation store because the documented outbound entry point
cannot route speech into Orbit. A status callback reports lifecycle events,
not speech transcripts. The speech recognition template is Twilio's demo.

Twilio documents verified recipients, domestic calls only, a ten-minute per-call
limit, and trial expiry/quotas. Verify the Indian recipient and ensure your
trial account permits domestic +91 calling in Console. Verification alone does
not guarantee account/geographic eligibility. Copy the trial Voice From number
shown for that recipient. No upgrade or payment method is used by this code.
Twilio remains the final authority on verification, eligibility and quota.

## Setup and run

Use the existing `backend/.env` credentials. Add the non-secret settings from
`.env.example`; **do not overwrite existing credentials**. Set
`TWILIO_VERIFIED_NUMBERS` to a comma-separated list of already verified Indian
mobile numbers, for example `+919876543210` (replace with your own number).
This local allowlist does not perform Twilio verification.

From the backend directory, using the existing virtual environment:

```sh
.venv/bin/python -m services.calls +919876543210 --idempotency-key reminder-123
```

This command places a real call when configured. No public outbound-call HTTP
endpoint is exposed. Existing backend callers can use:

```python
from services.calls import initiate_call

result = await initiate_call("+919876543210", idempotency_key="reminder-123")
```

The result includes `call_sid`, `call_status`, `deduplicated`,
`mode="trial_template"` and `conversational=False`. It no longer contains LiveKit
room/participant fields. A successful response means Twilio accepted the call,
not that the recipient answered. SDK errors are sanitized; inspect Twilio logs
using the returned numeric code rather than logging credential-bearing errors.

The permitted `TWILIO_TRIAL_TEMPLATE` values (also accepted by `--template`) are:

- `voice_text_to_speech` (default)
- `voice_speech_recognition`
- `voice_keyboard_input`
- `voice_play_audio`

Only `to`, the fixed Console trial `from_`, the exact template `url`, and an
optional `status_callback` are sent. No configurable time-limit parameter is
sent because the trial API's documented parameter list does not permit one.
Twilio enforces its ten-minute limit. Custom greeting, turn count, duration,
and contextual LLM conversation cannot be configured in this template flow.

## Optional status callbacks

Run `.venv/bin/python -m uvicorn main:app --port 8000` in `backend` and expose
that port using a public HTTPS tunnel. Set `TWILIO_PUBLIC_BASE_URL` to its origin,
such as `https://your-tunnel.ngrok-free.app`. Restart processes after changing
settings. New calls then request status callbacks at:

`POST /api/voice/twilio/status`

Callbacks require the Twilio SDK's signature check and the expected Account SID.
The signature uses the configured external HTTPS origin, not forwarded headers.
Default completed/failure callbacks update the persisted result. Repeated events
are safe, and late events cannot overwrite a terminal status. Events arriving
before the call-create response are retained and applied when the result saves.
See [Twilio webhook security](https://www.twilio.com/docs/usage/webhooks/webhooks-security).

`GET /api/voice/twilio/capabilities` explains the enabled mode without credentials.
The existing `POST /twilio/voice` remains an inbound greeting demo, now returning
SDK-generated XML and requiring a valid Twilio signature. It is never selected
for outbound calls and does not connect to an AI agent.

## Duplicate protection and storage

SQLite at `backend/var/twilio_calls.sqlite3` replaces no existing database:
`database.py`, `models.py`, and `services/llm.py` were empty. No Redis or
PostgreSQL integration existed to reuse. The ledger contains hashed recipient,
request and parameter identifiers, Call SIDs and result/status data; no speech
or conversation history is stored. Protect this directory as application data.

Use the **same idempotency key** on retries. Completed API results are replayed
for 24 hours. Reusing a key for different parameters fails. A ten-minute
recipient guard also catches repeated calls with different or omitted keys.
Concurrent pending requests fail safely and can be retried with the same key
after the first result saves. Keep a shared persistent ledger across workers
on one machine; separate deployments with separate ledgers cannot deduplicate.

Known 4xx rejections allow a new request key after correcting configuration;
408, network failures, 5xx responses, and crashes leave pending/unknown holds.
The SDK does not retry call creation. Holds do not expire automatically, since
the remote call may have been accepted. Reconcile against Twilio call logs
before an operator removes a held row from `call_requests`; deleting a hold
without reconciliation can permit a duplicate call. Known results and status
events older than 24 hours are cleaned up on subsequent outbound requests.
The ten-minute guard can also suppress an intentional immediate redial.
Replayed requests do not extend that guard or the original retention window.

## Existing voice agent and future work

`voice/agent.py` is unchanged and can still run its independent LiveKit sessions.
Its model is configured in `AgentSession`; `services/llm.py` contains no existing
LLM backend. No second LLM integration was introduced.

A future turn-based Say/Gather implementation needs an explicitly supported
custom outbound entry point for this account, not merely verb support. It
would also need a shared LLM adapter, per-Call-SID history, authenticated Gather
webhooks with turn deduplication, empty-speech handling, hop/turn limits and an
LLM deadline below Twilio's documented five-second TwiML fetch timeout. Such a
loop would be turn based, not real-time full-duplex streaming.

## Offline validation

```sh
.venv/bin/python -m pip install -r requirements-dev.txt
.venv/bin/python -m unittest discover -s tests -v
```

Tests use fake credentials, temporary SQLite ledgers and a mocked Twilio client.
They never place a real call. Live account eligibility and actual telephone
connectivity require a separately initiated test with your verified number.
