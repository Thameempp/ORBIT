"""Room-scoped browser voice credentials for Orbit's authenticated owner."""

import json
import os
from dataclasses import dataclass, field
from datetime import timedelta
from urllib.parse import urlsplit
from uuid import UUID, uuid4

from dotenv import load_dotenv
from livekit import api

from config import BACKEND_DIR
from services.conversations import ConversationStore

SESSION_SECONDS = 600


@dataclass(frozen=True)
class BrowserVoiceSettings:
    url: str
    api_key: str = field(repr=False)
    api_secret: str = field(repr=False)
    agent_name: str = "orbit-agent"

    @classmethod
    def from_env(cls):
        load_dotenv(BACKEND_DIR / ".env")
        names = ("LIVEKIT_URL", "LIVEKIT_API_KEY", "LIVEKIT_API_SECRET")
        if any(not os.getenv(name, "").strip() for name in names):
            raise ValueError("Configure LIVEKIT_URL, LIVEKIT_API_KEY and LIVEKIT_API_SECRET for browser voice.")
        url = os.environ["LIVEKIT_URL"].strip().rstrip("/")
        parts = urlsplit(url)
        if parts.scheme not in {"https", "wss"} or not parts.hostname or parts.username or parts.password:
            raise ValueError("LIVEKIT_URL must be an HTTPS or WSS project URL.")
        url = "wss://" + parts.netloc + parts.path
        agent_name = os.getenv("LIVEKIT_AGENT_NAME", "orbit-agent").strip()
        if not agent_name:
            raise ValueError("LIVEKIT_AGENT_NAME cannot be empty.")
        return cls(url, os.environ["LIVEKIT_API_KEY"].strip(), os.environ["LIVEKIT_API_SECRET"].strip(), agent_name)


def room_name(session_id):
    return "orbit-web-" + UUID(session_id).hex


def participant_identity(session_id):
    return "orbit-web-owner-" + UUID(session_id).hex


def browser_metadata(raw):
    """Only server-created dispatch metadata enables the owner's web tools."""
    try:
        value = json.loads(raw or "{}")
    except (ValueError, TypeError):
        return None
    if not isinstance(value, dict) or value.get("mode") != "browser":
        return None
    try:
        session_id = UUID(value["session_id"]).hex
        if value["participant_identity"] != participant_identity(session_id):
            raise ValueError()
    except (KeyError, ValueError, TypeError, AttributeError):
        raise ValueError("Browser dispatch metadata is invalid.") from None
    result = {"session_id": session_id, "participant_identity": participant_identity(session_id)}
    if value.get("conversation_id"):
        try:
            result["conversation_id"] = UUID(value["conversation_id"]).hex
        except (ValueError, TypeError, AttributeError):
            raise ValueError("Browser conversation metadata is invalid.") from None
    if 'interview' in value:
        if type(value['interview']) is not bool:
            raise ValueError('Browser interview mode must be a boolean.')
        result['interview'] = value['interview']
    return result


def create_browser_session(settings=None, *, conversation_id=None, store=None, interview=False):
    if type(interview) is not bool:
        raise ValueError('Interview mode must be a boolean.')
    settings = settings or BrowserVoiceSettings.from_env()
    session_id = uuid4().hex
    room = room_name(session_id)
    identity = participant_identity(session_id)
    conversation_id = (store or ConversationStore()).bind_session(session_id, conversation_id)
    metadata = json.dumps({"mode": "browser", "session_id": session_id, "participant_identity": identity, "conversation_id": conversation_id, "interview": interview})
    token = (api.AccessToken(settings.api_key, settings.api_secret)
             .with_identity(identity).with_name("You")
             .with_ttl(timedelta(minutes=2))
             .with_grants(api.VideoGrants(room_join=True, room=room, can_publish=True,
                                         can_subscribe=True, can_publish_data=True,
                                         can_publish_sources=["microphone"], can_update_own_metadata=False))
             .with_room_config(api.RoomConfiguration(name=room, empty_timeout=30,
                                                    departure_timeout=10, max_participants=2,
                                                    agents=[api.RoomAgentDispatch(agent_name=settings.agent_name, metadata=metadata)]))
             .to_jwt())
    # Dispatch happens only when this token creates its unique room on join.
    return {"session_id": session_id, "url": settings.url, "token": token,
            "room_name": room, "max_duration_seconds": SESSION_SECONDS, "conversation_id": conversation_id}


async def end_browser_session(session_id):
    room = room_name(session_id)
    settings = BrowserVoiceSettings.from_env()
    async with api.LiveKitAPI(url=settings.url, api_key=settings.api_key, api_secret=settings.api_secret) as client:
        try:
            await client.room.delete_room(api.DeleteRoomRequest(room=room))
        except api.TwirpError as error:
            if error.code != "not_found":
                raise
    ConversationStore().close_session(session_id)
