"""Read and manage timed events on an owned Google calendar."""

from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator

from services.google_client import GoogleClient, resource_id, result_limit


class EventInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    summary: str = Field(min_length=1, max_length=1024)
    start: AwareDatetime
    end: AwareDatetime
    description: str = Field(default="", max_length=8192)
    location: str = Field(default="", max_length=1024)

    @model_validator(mode="after")
    def valid_interval(self):
        if self.end <= self.start:
            raise ValueError("Event end must be later than start.")
        return self


def event_result(item):
    return {key: item[key] for key in ("id", "summary", "description", "location", "start", "end", "status", "htmlLink") if key in item}


class GoogleCalendarService:
    def __init__(self, client: GoogleClient | None = None):
        self.client = client or GoogleClient()

    def path(self):
        return "/calendars/" + resource_id(self.client.settings.calendar_id) + "/events"

    async def list_events(self, time_min: datetime | None = None, time_max: datetime | None = None, limit=10, page_token=""):
        time_min = time_min or datetime.now(timezone.utc)
        for value in (time_min, time_max):
            if value is not None and (value.tzinfo is None or value.utcoffset() is None):
                raise ValueError("Calendar times require a UTC offset, such as +05:30.")
        if time_max is not None and time_max <= time_min:
            raise ValueError("time_max must be later than time_min.")
        params = {"timeMin": time_min.isoformat(), "maxResults": result_limit(limit),
                  "singleEvents": "true", "orderBy": "startTime", "timeZone": self.client.settings.timezone,
                  "pageToken": page_token}
        if time_max:
            params["timeMax"] = time_max.isoformat()
        result = await self.client.request("calendar", "GET", self.path(), params=params)
        return {"events": [event_result(x) for x in result.get("items", [])], "next_page_token": result.get("nextPageToken")}

    def body(self, event: EventInput):
        zone = ZoneInfo(self.client.settings.timezone)
        return {"summary": event.summary, "description": event.description, "location": event.location,
                "start": {"dateTime": event.start.astimezone(zone).isoformat(), "timeZone": self.client.settings.timezone},
                "end": {"dateTime": event.end.astimezone(zone).isoformat(), "timeZone": self.client.settings.timezone}}

    async def create_event(self, event: EventInput):
        return event_result(await self.client.request("calendar", "POST", self.path(), params={"sendUpdates": "none"}, body=self.body(event)))

    async def update_event(self, event_id: str, event: EventInput):
        return event_result(await self.client.request("calendar", "PATCH", self.path() + "/" + resource_id(event_id), params={"sendUpdates": "none"}, body=self.body(event)))
