# Orbit: Twilio Elastic SIP Trunking + LiveKit

Orbit uses the shared hotel Twilio account and its own LiveKit project with
`SIP_PROVIDER=twilio`.
The API verifies the destination and dispatches `orbit-agent`; the worker dials
through a stored LiveKit SIP trunk, waits for answer and starts the conversation.

For Gmail, Google Tasks and Calendar actions during the call, follow
[GOOGLE_SETUP.md](GOOGLE_SETUP.md) to authorize your Google account.

The voice LLM is Gemini 3.5 Flash-Lite through the **direct Google Gemini API**,
using `GOOGLE_API_KEY` (or `GEMINI_API_KEY`) from `.env`. Its endpoint is pinned to
`https://generativelanguage.googleapis.com`. The legacy setting name
`LIVEKIT_LLM_MODEL=google/gemini-3.5-flash-lite` selects the model; it does not route
inference through LiveKit. Minimal thinking and streamed output support short
spoken replies, with ElevenLabs realtime English STT, Cartesia TTS and the existing
reminder/Google tools. LiveKit remains the audio/SIP transport. Cloud session
recording, transcript, log and trace uploads are disabled. See
[direct routing and model pricing](VOICE_COSTS.md).

For STT, noise cancellation and per-turn delay measurements, see
[VOICE_TUNING.md](VOICE_TUNING.md).

```mermaid
flowchart LR
    Client --> API[FastAPI: verify recipient]
    API --> Worker[LiveKit Orbit worker]
    Worker --> SIP[LiveKit outbound SIP trunk]
    SIP --> Twilio
    Twilio --> Phone[Verified recipient]
```

## Current connection: shared Twilio account, separate Orbit project

On November 3, 2026, Orbit was connected to the hotel project's existing Twilio
account, as requested. Orbit retains its original LiveKit URL, API credentials,
voice models, API token and local call ledger. The hotel project's `.env`,
LiveKit trunk and worker configuration were not changed.

| Component | Active configuration |
| --- | --- |
| Twilio account | Hotel project's existing active Trial account |
| Twilio native trunk | Existing shared provider trunk; no second provider trunk created |
| Twilio authentication | New Orbit-specific Credential List, added alongside the hotel's original list |
| Caller | Existing account-owned number used by that provider trunk |
| Orbit LiveKit project | Original Orbit project, separate from the hotel project |
| Orbit LiveKit outbound trunk | `ST_7pvQwutNoQpV` |
| Orbit worker | `orbit-agent` |
| Hotel worker | `general-assistant` |
| Requested mobile ending 6627 | Verified in the selected Twilio account |
| Latest observed outbound sessions | Completed; worker and telephone connected |

Both applications share the Twilio account's caller identity, usage units and
provider limits. Their named agents and rooms remain separate. Original SIP
credentials were retained, and no inbound phone routing or origination URI was
changed. A private backup of Orbit's previous configuration is kept under the
ignored `backend/var/account-switch/` directory.

The former Orbit-only Twilio account returned a trial-feature denial. That
result belongs to the former account; it does not describe the selected hotel
account, whose SIP management API is accessible.

## Inspect the setup

From `backend`:

```sh
.venv/bin/python -m integration.sip_setup --check
```

This is read-only. It separates authentication, caller eligibility, native SIP
management access and the existing LiveKit trunk configuration. The important
fields include:

```json
{
  "credentials_valid": true,
  "caller_eligible": true,
  "trunk_management_checked": true,
  "trunk_management_allowed": true,
  "trunk_management_http_status": 200,
  "trunk_management_error_code": null,
  "trunk_management_trial_denied": false,
  "configured_trunk_exists": true,
  "routes_to_twilio": true,
  "caller_matches_trunk": true
}
```

If existing LiveKit SIP trunks are configured, they can still be inspected when
the management API denies access. A management denial is not proof that an
already provisioned carrier trunk cannot carry a call. Orbit now has its own configured LiveKit trunk pointing at the shared provider trunk.

`caller_verified` checks whether the configured outgoing caller number appears
in Twilio's Verified Caller IDs list. The current caller is an account-owned
Twilio number, so `caller_owned: true`, `caller_verified: false` and
`caller_eligible: true` are expected. These fields do not describe the recipient.
The requested recipient ending 6627 is already in this account's Verified Caller
IDs; Orbit checks recipient verification separately before dispatching a call.

## Provision Twilio and LiveKit

```sh
.venv/bin/python -m integration.sip_setup --provision
```

This mode first checks native Twilio trunk access. Only when access succeeds,
it creates or reuses:

1. A Twilio Elastic SIP trunk named `orbit-twilio-outbound` with a unique
   `<name>.pstn.twilio.com` termination domain.
2. A SIP Credential List with a dedicated username/password, attached to that
   trunk for termination authentication.
3. A matching TCP LiveKit outbound trunk named `orbit-twilio-outbound`.

The helper saves the real provider IDs, domain, SIP credentials and LiveKit
ST_ ID in `backend/.env`. It does not buy numbers, change billing, reroute inbound
numbers, initiate verification messages or make calls. It does not use TwiML
Dial/Sip, a media stream or the LiveKit Twilio Connector.

Orbit is already provisioned. With the ST_ ID configured, this command inspects
the existing connection without changing the shared provider trunk. Do not clear
the saved provider IDs or credentials to create another trunk unnecessarily. Network failures during resource
creation are not automatically retried; inspect saved IDs and Twilio Console
before rerunning. Existing SIP credentials are reused without password rotation.

## When Twilio denies provisioning

This troubleshooting section applies if a future account switch loses SIP access.
In Twilio Console, select the account whose SID matches Orbit's `.env`, then
open Elastic SIP Trunking → Trunks. If it also shows Upgrade/feature unavailable,
Twilio must resolve the account entitlement. Neither a CLI installation nor a
local environment setting grants access to a disabled provider product.

For support, describe the exact issue:

> The active Trial account authenticates successfully and its owned-number and
> Verified Caller ID APIs work. GET https://trunking.twilio.com/v1/Trunks returns
> HTTP 401/code 20003 with an explicit trial-feature denial. The Elastic SIP
> documentation describes trial support. Is native Elastic SIP Trunking enabled
> for this account, and can it be enabled without upgrading?

Provide an Account SID through Twilio's support channel if needed, never an Auth
Token. The application cannot decide or alter that entitlement. No automatic
upgrade or account substitution is performed.

## Register an already configured provider trunk

If a native Twilio trunk already exists, put its actual termination hostname and
matching Credential List username/password in `.env`, then run:

```sh
.venv/bin/python -m integration.sip_setup
```

This legacy mode checks the provider inventory and registers a matching LiveKit
trunk. Alternatively create the outbound trunk directly in Orbit's LiveKit
project, using the real Twilio hostname, matching SIP credentials, TCP and the
account-owned/verified E.164 caller. Set `SIP_OUTBOUND_TRUNK_ID` to the resulting
LiveKit **ST_...** ID. An invented provider hostname or a trunk ID from another
LiveKit project cannot establish working SIP connectivity.

## Environment

Existing account credentials stay private in `.env`:

```dotenv
SIP_PROVIDER=twilio
TWILIO_TRIAL_MODE=true
LIVEKIT_AGENT_NAME=orbit-agent
LIVEKIT_SIP_RINGING_SECONDS=45
LIVEKIT_SIP_MAX_CALL_SECONDS=600
```

`TWILIO_PHONE_NUMBER` must be an account-owned voice number or a verified caller
ID. Twilio still enforces caller and destination restrictions. The local trial
flag never overrides a live account type of Trial. The SIP path reads actual
Verified Caller IDs; the `TWILIO_VERIFIED_NUMBERS` setting is only for the separate
legacy template demo.

Provisioning fills `TWILIO_SIP_TRUNK_SID`, `TWILIO_SIP_TRUNK_DOMAIN`,
`TWILIO_SIP_CREDENTIAL_LIST_SID`, `TWILIO_SIP_AUTH_USERNAME`,
`TWILIO_SIP_AUTH_PASSWORD` and `SIP_OUTBOUND_TRUNK_ID`. The legacy alias
`LIVEKIT_SIP_OUTBOUND_TRUNK_ID` is also saved; both ST_ IDs must agree. Twilio TK...
and CL... IDs cannot substitute for the LiveKit ST_ ID.

## Run the API and worker after the trunk is ready

Restart any older Orbit API/worker processes so they reload the new `.env`.
Run these in separate terminals from `backend`. Port 8001 is used to avoid
colliding with another project's backend:

```sh
.venv/bin/python -m voice.agent dev
```

```sh
.venv/bin/python -m uvicorn main:app --host 127.0.0.1 --port 8001
```

The worker must register under `orbit-agent` in Orbit's LiveKit project. The API
and worker must share the SQLite ledger selected by `SIP_CALL_STATE_DB` (or the
legacy `TWILIO_CALL_STATE_DB`). A worker on a separate host requires shared
storage or an authenticated state service before deployment.

### Live call transcripts in the terminal

Watch the terminal running `python -m voice.agent dev`. After the phone answers,
the worker prints caller transcription updates immediately and Orbit's replies
as they are committed to the conversation. Each line includes local time and
the room name so concurrent calls can be distinguished:

```text
[15:10:02] [orbit-outbound-ses_...] Caller (partial): I need help
[15:10:03] [orbit-outbound-ses_...] Caller: I need help with my reminders.
[15:10:05] [orbit-outbound-ses_...] Orbit: Which reminder would you like to change?
```

Partial caller text may change as speech recognition improves it. Interrupted
agent replies are labelled `Orbit (interrupted)`. Transcripts appear in the voice
worker terminal, not the API terminal. A failed SIP connection produces no call
transcript because the conversation has not started. Restart the worker after
updating the code if it has not reloaded automatically.

To explicitly place a real call to an eligible verified recipient:

```sh
.venv/bin/python -m services.sip_calls +919876543210 --idempotency-key reminder-123
```

Replace the sample number with the intended destination verified in the selected
Twilio account. This command places a real call; none was initiated during the
account switch. The API at `http://127.0.0.1:8001` also exposes:

- `POST /api/v1/outbound-calls` with `phone_number` and optional `greeting`
- `GET /api/v1/outbound-calls/{session_id}` for status
- `POST /api/v1/phone-verifications/status` for read-only verification checks

The endpoints require `Authorization: Bearer <ORBIT_API_TOKEN>`. Outbound calls
also require `Idempotency-Key`. Accepted dispatch returns `202` and initially
`status: connecting`; it does not mean answered. The worker updates the saved
status as the call connects and ends. The read-only setup check always reports
`runtime_call_tested: false`, because it never dials.

Answered sessions expose `answered_at`, `agent_ready_at` and
`greeting_started_at`. The worker warms voice connections while dialing, waits
for SIP answer before speaking, and uses a short conversational opening for
automatic notifications. It waits for the caller's reply before discussing items.

The ledger replays requests for 24 hours, guards rapid recipient duplicates and
atomically claims worker jobs. Unknown outcomes remain held for reconciliation;
no automatic redial or provider fallback is used. Caller/destination eligibility,
country permissions, account limits and actual audio quality must all be
validated separately. Orbit's existing voice models and instructions are retained.

## Validation and primary sources

```sh
.venv/bin/python -m unittest discover -s tests -v
```

Tests mock cloud APIs and never provision or dial.

- [Twilio Elastic SIP Trunking and trial caller requirements](https://www.twilio.com/docs/sip-trunking)
- [Twilio current trial-account guide](https://www.twilio.com/docs/usage/trials)
- [Twilio error 20003](https://www.twilio.com/docs/api/errors/20003)
- [LiveKit: Twilio provider setup](https://docs.livekit.io/telephony/start/providers/twilio/)
- [LiveKit: outbound SIP calls](https://docs.livekit.io/telephony/making-calls/outbound-calls/)
