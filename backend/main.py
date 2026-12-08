import asyncio
import logging
import os
from contextlib import asynccontextmanager, suppress

from fastapi import FastAPI
from integration.twilio.webhook import router as twilio_router
from routes.calls import router as calls_router
from routes.google import router as google_router
from routes.automation import router as automation_router
from routes.reminders import router as reminders_router
from routes.google_oauth import router as google_oauth_router
from services.scheduler import AutomationMonitor, AutomationSettings
from routes.session import router as session_router
from routes.workspace import router as workspace_router
from routes.voice import router as voice_router
from routes.conversations import router as conversations_router
from routes.github import router as github_router
from routes.connections import router as connections_router
from routes.livekit_webhook import router as livekit_webhook_router
from fastapi.staticfiles import StaticFiles
from pathlib import Path


@asynccontextmanager
async def lifespan(app):
    monitor_task = None
    try:
        settings = AutomationSettings.from_env()
        if settings.enabled or os.getenv('ORBIT_GOOGLE_REMINDER_SYNC_ENABLED', '').lower() == 'true':
            monitor_task = asyncio.create_task(AutomationMonitor(settings).run(), name="orbit-google-monitor")
    except (ValueError, RuntimeError) as error:
        logging.getLogger("uvicorn.error").error("Orbit automation could not start: %s", error)
    try:
        yield
    finally:
        if monitor_task:
            monitor_task.cancel()
            with suppress(asyncio.CancelledError):
                await monitor_task


app = FastAPI(lifespan=lifespan)

app.include_router(twilio_router)
app.include_router(livekit_webhook_router)
app.include_router(calls_router)
app.include_router(google_router)
app.include_router(automation_router)
app.include_router(reminders_router)
app.include_router(google_oauth_router)
app.include_router(session_router)
app.include_router(workspace_router)
app.include_router(voice_router)
app.include_router(conversations_router)
app.include_router(github_router)
app.include_router(connections_router)

frontend_dist = Path(__file__).resolve().parent.parent / "frontend" / "dist"
if frontend_dist.is_dir():
    app.mount("/", StaticFiles(directory=frontend_dist, html=True), name="orbit-frontend")
