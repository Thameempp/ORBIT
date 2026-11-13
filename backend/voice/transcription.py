"""Print call transcripts in the voice worker's terminal."""

from datetime import datetime

from livekit.agents import AgentSession, ConversationItemAddedEvent, UserInputTranscribedEvent
from livekit.agents.llm import ChatMessage


def attach_terminal_transcription(session: AgentSession, *, room_name: str) -> None:
    last_interim = ""

    def emit(speaker: str, text: str, created_at: float) -> None:
        # Keep every event on one line, even if the transcript contains newlines.
        text = " ".join(text.split())
        if text:
            timestamp = datetime.fromtimestamp(created_at).astimezone().strftime("%H:%M:%S")
            print(f"[{timestamp}] [{room_name}] {speaker}: {text}", flush=True)

    @session.on("user_input_transcribed")
    def on_user_input_transcribed(event: UserInputTranscribedEvent) -> None:
        nonlocal last_interim
        text = " ".join(event.transcript.split())
        if not text:
            return
        if event.is_final:
            last_interim = ""
            emit("Caller", text, event.created_at)
        elif text != last_interim:
            last_interim = text
            emit("Caller (partial)", text, event.created_at)

    @session.on("conversation_item_added")
    def on_conversation_item_added(event: ConversationItemAddedEvent) -> None:
        item = event.item
        if isinstance(item, ChatMessage) and item.role == "assistant":
            speaker = "Orbit (interrupted)" if item.interrupted else "Orbit"
            emit(speaker, item.text_content or "", event.created_at)
