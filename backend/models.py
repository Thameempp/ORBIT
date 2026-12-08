"""Public reminder states and database record serialization."""

import json
from datetime import datetime, timezone
from enum import Enum
from zoneinfo import ZoneInfo


class ReminderStatus(str, Enum):
    scheduled = "scheduled"
    connecting = "connecting"
    in_call = "in_call"
    notified = "notified"
    completed = "completed"
    canceled = "canceled"
    failed = "failed"
    uncertain = "uncertain"
    expired = "expired"


DELIVERY_STATES = {
    "scheduled": ("pending",), "connecting": ("dispatching", "dispatched"),
    "in_call": ("active",), "notified": ("completed",), "completed": ("done",),
    "canceled": ("canceled",), "failed": ("failed",), "uncertain": ("uncertain",), "expired": ("expired",),
}


def reminder_source_identity(payload):
    if payload.get("task_id"):
        return json.dumps(["task", payload.get("task_list_id"), payload["task_id"]])
    if payload.get("message_id"):
        return json.dumps(["email", payload["message_id"]])
    if payload.get("event_id"):
        return json.dumps(["calendar", payload.get("calendar_id"), payload["event_id"]])
    return None


def reminder_record(row, timezone_name):
    row = dict(row)
    payload = json.loads(row["payload"])
    status = next((key for key, states in DELIVERY_STATES.items() if row["state"] in states), row["state"])
    return {
        "id": row["id"], "title": payload.get("title") or payload.get("subject") or payload.get("summary") or "Untitled reminder",
        "notes": payload.get("notes", ""), "remind_at": datetime.fromtimestamp(row["due"], ZoneInfo(timezone_name)).isoformat(),
        "timezone": timezone_name, "status": status, "delivery_state": row["state"], "revision": row["revision"],
        "source": row["kind"], "source_reference": {k: payload[k] for k in ("task_id", "task_list_id", "message_id", "event_id", "calendar_id") if k in payload},
        "created_at": datetime.fromtimestamp(row["created"], timezone.utc).isoformat(),
        "updated_at": datetime.fromtimestamp(row["updated"], timezone.utc).isoformat(),
        "batch_id": row["batch_id"], "schedule_overridden": payload.get("schedule_overridden", False),
        "google_sync": payload.get("google_sync"),
    }
