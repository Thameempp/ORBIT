"""Authenticated microphone-to-agent browser sessions; no SIP calls."""

from uuid import UUID
import sqlite3

from fastapi import APIRouter, Depends, HTTPException, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, StrictBool

from routes.calls import require_api_token
from services.browser_voice import create_browser_session, end_browser_session
from services.conversations import ConversationStore
from services.voice_latency import VoiceLatencyStore
from voice.providers import provider_status

router = APIRouter(prefix="/api/v1/voice/sessions", tags=["Browser voice"], dependencies=[Depends(require_api_token)])


@router.get('/latency')
def latency_summary():
    return JSONResponse(VoiceLatencyStore().summary(), headers={'Cache-Control': 'no-store'})


class VoiceInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    conversation_id: UUID | None = None
    interview: StrictBool = False


@router.post("", status_code=201)
@router.post("/", status_code=201)
async def create(payload: VoiceInput | None = None):
    try:
        status = provider_status()
        if not status['configured']:
            raise ValueError('Direct voice providers are not configured. Add ' + ', '.join(status['missing_keys']) + ' to backend/.env.')
        identifier = payload.conversation_id.hex if payload and payload.conversation_id else None
        return JSONResponse(create_browser_session(conversation_id=identifier, interview=payload.interview if payload else False), status_code=201, headers={"Cache-Control": "no-store"})
    except ValueError as error:
        raise HTTPException(503, str(error)) from None
    except (OSError, sqlite3.Error):
        raise HTTPException(503, "Conversation storage is unavailable. Your microphone can be safely released.") from None


@router.delete("/{session_id}", status_code=204)
@router.delete("/{session_id}/", status_code=204)
async def end(session_id: UUID):
    try:
        await end_browser_session(session_id.hex)
    except ValueError as error:
        raise HTTPException(503, str(error)) from None
    except Exception:
        raise HTTPException(502, "Could not close the voice room. Your local microphone has been released; the room expires automatically.") from None
    return Response(status_code=204)


@router.get("/{session_id}")
@router.get("/{session_id}/")
async def session_status(session_id: UUID):
    try:
        return JSONResponse({'error': ConversationStore().voice_error(session_id.hex)},
                            headers={'Cache-Control': 'no-store'})
    except (OSError, sqlite3.Error):
        raise HTTPException(503, 'Voice session status is unavailable.') from None
