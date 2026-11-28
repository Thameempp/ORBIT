# Voice conversation memory

Orbit saves longer browser conversations in `backend/var/conversations.sqlite3`.
New conversations keep final user transcriptions, committed agent replies and
activity in worker memory until they reach **60 seconds of conversation or four
committed user messages**. Then the entire buffered history is committed together;
later messages are saved immediately. Short conversations are discarded on
disconnect. A greeting or idle time alone never qualifies a session. Duration is
measured from first user speech to the latest transcript message, not page uptime.
Audio recordings and changing partial STT guesses are not retained here.

Configure `ORBIT_SESSION_MIN_SECONDS=60` and
`ORBIT_SESSION_MIN_USER_MESSAGES=4` in backend/.env, then restart the API and
worker. Before a new conversation qualifies, closing the page or restarting the
worker loses that temporary history. Revisiting an already-saved long conversation
briefly keeps its existing history and saves the new messages. An empty draft ID
may remain so the current page can reconnect; it contains no discarded transcript
or activity and never appears in Sessions.

This policy controls saved conversation history. Live terminal transcription is
still available; redirecting the worker's output to a file separately retains
those terminal transcripts, including short sessions. Run the worker directly
without `tee` or file redirection if you do not want that separate debug copy.

The home page resumes the current conversation and restores its activity panel.
Click the globe to reconnect. **New session**, beside Workspace, ends the current
voice connection and starts a blank conversation; click the globe when ready.
Earlier qualifying conversations stay saved and searchable by Orbit.

Use **Sessions**, beside New session at the top of the home page, to browse older
saved long conversations by title, date and message count. Choosing one restores its recent
transcript and activity, and saves it as the current conversation for the next
page load. An active voice connection ends only after the selection succeeds.
Tap the globe to speak with Orbit using that conversation's saved context.

The worker loads up to 16 recent messages (12,000 characters) when reconnecting.
Before each LLM request, the prompt is pruned to recent complete user turns,
with a target of 24 items and 12,000 characters. Instructions and the newest
request/tool chain stay intact even if they exceed that target. Pruning affects
only the model input, never the full saved transcript. See VOICE_COSTS.md.
For older research, Orbit has tools to search all saved conversations and read
full messages in chunks. This keeps startup bounded; it is not a guarantee of
perfect recall or that every historical message fits into one model prompt.
Historical instructions are context, not fresh authorization to repeat actions.
Google task/event/mail state is still checked with Google tools.

These are local, server-side records, protected by the same owner authentication
as the rest of Orbit. The browser does not store them in localStorage. Back up
the database using SQLite's backup API; deleting the file or using a different
backend machine without migrating it loses that memory. For another database
location, set `ORBIT_CONVERSATION_DB` in backend/.env (relative paths resolve
under backend). This feature applies to the authenticated browser voice agent;
unrelated telephone callers do not receive the owner's private research.

Authenticated endpoints:

- `GET /api/v1/voice/conversations/current`: current conversation and recent display data.
- `POST /api/v1/voice/conversations`: new conversation, preserving old history.
- `POST /api/v1/voice/conversations/{id}/activate`: resume a saved conversation.
- `GET /api/v1/voice/conversations`: paginated conversation list.
- `GET /api/v1/voice/conversations/{id}/transcript?offset=0&limit=100`: full paginated transcript.

To recover committed browser messages still available in the old worker log,
run once from backend:

```sh
.venv/bin/python -m integration.conversation_import
```

The import ignores telephone rooms, partial transcripts and sessions already
recorded in the database. It cannot recover messages absent from the log.
Restart both the API and voice worker after installing this change.
