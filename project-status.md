# Orbit — Implementation Notes

Things that are intentionally not implemented or deliberately scoped out of the current build.

| Item | Status |
|---|---|
| Multi-user support | ❌ Strictly single-owner |
| Inbound SIP calls | ❌ `/twilio/voice` stub only — says "Hello!" and hangs up |
| Email automation (auto-send) | ❌ Only on explicit user request during a call |
| Push / browser notifications | ❌ All alerts delivered via phone call |
| Audio recording | ❌ Transcripts saved, no audio stored |
| LiveKit Inference | ❌ Explicitly disabled (`ORBIT_AI_ROUTING=direct`) |
| AWS EventBridge / PostgreSQL | ❌ Never used — SQLite + asyncio scheduler only |
