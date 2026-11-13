"""Authenticated, single-owner Google Workspace endpoints."""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

from integration.google_setup import check_connection
from routes.calls import require_api_token
from services.gmail import GmailService
from services.google_auth import GoogleIntegrationError
from services.google_calendar import EventInput, GoogleCalendarService
from services.google_tasks import GoogleTasksService, TaskInput

router = APIRouter(prefix="/api/v1/google", tags=["Google"], dependencies=[Depends(require_api_token)])
Limit = Annotated[int, Query(ge=1, le=20)]


async def execute(operation):
    try:
        return await operation
    except GoogleIntegrationError as error:
        raise HTTPException(503, str(error)) from None
    except ValueError as error:
        raise HTTPException(422, str(error)) from None


class EmailInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    to: str = Field(min_length=3, max_length=254)
    subject: str = Field(min_length=1, max_length=998)
    body: str = Field(min_length=1, max_length=50000)


@router.get("/status")
async def status():
    return await execute(check_connection())


@router.get("/emails")
async def emails(query: str = "in:inbox", limit: Limit = 5, page_token: str = ""):
    return await execute(GmailService().list_messages(query, limit, page_token))


@router.get("/emails/{message_id}")
async def email(message_id: str):
    return await execute(GmailService().read_message(message_id))


@router.post("/emails/drafts", status_code=201)
async def draft(payload: EmailInput):
    return await execute(GmailService().create_draft(**payload.model_dump()))


@router.post("/emails/send")
async def send(payload: EmailInput):
    """Send an email immediately when explicitly requested by the authenticated owner."""
    return await execute(GmailService().send_email(**payload.model_dump()))


@router.get("/task-lists")
async def task_lists(limit: Limit = 20, page_token: str = ""):
    return await execute(GoogleTasksService().list_task_lists(limit, page_token))


@router.get("/tasks")
async def tasks(task_list_id: str = "", limit: Limit = 10, show_completed: bool = False, page_token: str = ""):
    return await execute(GoogleTasksService().list_tasks(task_list_id, limit, show_completed, page_token))


@router.post("/tasks", status_code=201)
async def create_task(payload: TaskInput, task_list_id: str = ""):
    return await execute(GoogleTasksService().create_task(payload, task_list_id))


@router.put("/tasks/{task_id}")
async def update_task(task_id: str, payload: TaskInput, task_list_id: str = ""):
    return await execute(GoogleTasksService().update_task(task_id, payload, task_list_id))


@router.post("/tasks/{task_id}/complete")
async def complete_task(task_id: str, task_list_id: str = ""):
    return await execute(GoogleTasksService().complete_task(task_id, task_list_id))


@router.get("/calendar/events")
async def events(time_min: AwareDatetime | None = None, time_max: AwareDatetime | None = None, limit: Limit = 10, page_token: str = ""):
    return await execute(GoogleCalendarService().list_events(time_min, time_max, limit, page_token))


@router.post("/calendar/events", status_code=201)
async def create_event(payload: EventInput):
    return await execute(GoogleCalendarService().create_event(payload))


@router.put("/calendar/events/{event_id}")
async def update_event(event_id: str, payload: EventInput):
    return await execute(GoogleCalendarService().update_event(event_id, payload))
