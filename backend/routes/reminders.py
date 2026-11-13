"""Authenticated CRUD and scheduling actions for persisted phone reminders."""

import asyncio
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query

from models import ReminderStatus
from routes.calls import require_api_token
from schemas import ReminderCreate, ReminderRevision, ReminderSnooze, ReminderUpdate
from services.reminders import ReminderConflict, ReminderNotFound, ReminderService

router = APIRouter(prefix="/api/v1/reminders", tags=["Reminders"], dependencies=[Depends(require_api_token)])


async def execute(operation):
    try:
        return await asyncio.to_thread(lambda: operation(ReminderService()))
    except ReminderNotFound as error:
        raise HTTPException(404, str(error)) from None
    except ReminderConflict as error:
        raise HTTPException(409, str(error)) from None
    except (ValueError, RuntimeError) as error:
        raise HTTPException(422, str(error)) from None


@router.post("", status_code=201)
async def create(payload: ReminderCreate):
    return await execute(lambda service: service.create(payload))


@router.get("")
async def reminders(status: ReminderStatus | None = None, query: str = "",
                    limit: Annotated[int, Query(ge=1, le=100)] = 20,
                    offset: Annotated[int, Query(ge=0)] = 0):
    return await execute(lambda service: service.list(status=status.value if status else None, query=query, limit=limit, offset=offset))


@router.get("/{reminder_id}")
async def reminder(reminder_id: str):
    return await execute(lambda service: service.get(reminder_id))


@router.patch("/{reminder_id}")
async def update(reminder_id: str, payload: ReminderUpdate):
    return await execute(lambda service: service.update(reminder_id, payload))


@router.post("/{reminder_id}/snooze")
async def snooze(reminder_id: str, payload: ReminderSnooze):
    return await execute(lambda service: service.change(reminder_id, action="snooze", **payload.model_dump()))


@router.post("/{reminder_id}/complete")
async def complete(reminder_id: str, payload: ReminderRevision):
    return await execute(lambda service: service.change(reminder_id, action="complete", **payload.model_dump()))


@router.post("/{reminder_id}/cancel")
async def cancel(reminder_id: str, payload: ReminderRevision):
    return await execute(lambda service: service.change(reminder_id, action="cancel", **payload.model_dump()))


@router.get("/{reminder_id}/history")
async def history(reminder_id: str, limit: Annotated[int, Query(ge=1, le=100)] = 50,
                  offset: Annotated[int, Query(ge=0)] = 0):
    return await execute(lambda service: service.history(reminder_id, limit=limit, offset=offset))
