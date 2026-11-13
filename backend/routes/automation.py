"""Read-only health and notification delivery state for the Google monitor."""

import asyncio

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict

from routes.calls import require_api_token
from services.scheduler import automation_status
from services.automation_store import AutomationStore
from database import database_path

router = APIRouter(prefix="/api/v1/automation", tags=["Automation"], dependencies=[Depends(require_api_token)])


@router.get("/status")
async def status():
    try:
        return await asyncio.to_thread(automation_status)
    except (ValueError, RuntimeError) as error:
        raise HTTPException(503, str(error)) from None


class PauseInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    paused: bool


@router.post("/pause")
async def pause(payload: PauseInput):
    def save():
        store = AutomationStore(database_path())
        store.set("runtime", "paused", payload.paused)
        return {"paused": payload.paused}
    return await asyncio.to_thread(save)
