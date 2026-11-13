"""Private persisted conversations, readable only by Orbit's authenticated owner."""

import asyncio
import sqlite3
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import JSONResponse

from routes.calls import require_api_token
from services.conversations import ConversationStore

router = APIRouter(prefix="/api/v1/voice/conversations", tags=["Conversation memory"], dependencies=[Depends(require_api_token)])


async def saved(operation):
    try:
        value = await asyncio.to_thread(operation)
        return JSONResponse(value, headers={"Cache-Control": "no-store"})
    except ValueError as error:
        raise HTTPException(404, str(error)) from None
    except (OSError, sqlite3.Error):
        raise HTTPException(503, "Conversation storage is unavailable.") from None


@router.get("/current")
async def current():
    return await saved(lambda: ConversationStore().snapshot())


@router.get("")
async def conversations(limit: int = Query(20, ge=1, le=100), offset: int = Query(0, ge=0)):
    return await saved(lambda: ConversationStore().list(limit, offset))


@router.post("", status_code=201)
async def create():
    response = await saved(lambda: ConversationStore().create())
    response.status_code = 201
    return response


@router.get("/{conversation_id}/transcript")
async def transcript(conversation_id: UUID, limit: int = Query(100, ge=1, le=500), offset: int = Query(0, ge=0)):
    return await saved(lambda: ConversationStore().transcript(conversation_id.hex, limit, offset))


@router.post("/{conversation_id}/activate")
async def activate(conversation_id: UUID):
    return await saved(lambda: ConversationStore().activate(conversation_id.hex))


@router.get("/{conversation_id}")
async def conversation(conversation_id: UUID):
    return await saved(lambda: ConversationStore().snapshot(conversation_id.hex))
