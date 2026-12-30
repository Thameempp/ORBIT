# Project tool records into the fields used by browser activity cards.
# Exclude resource identifiers, attachments and raw provider responses.
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime


def display_text(value, limit):
    return " ".join(value.split())[:limit] if isinstance(value, str) else ""


def _email_time(item):
    try:
        if item.get("internal_date"):
            return datetime.fromtimestamp(int(item["internal_date"]) / 1000, UTC).isoformat()
        if item.get("date"):
            return parsedate_to_datetime(item["date"]).isoformat()
    except (ValueError, TypeError, OverflowError, OSError):
        # An invalid email date leaves the display timestamp empty.
        return ""
    return ""


def _task(item):
    completed = item.get("status") == "completed"
    value = {
        "title": display_text(item.get("title"), 120) or "Untitled task",
        "subtitle": "Completed" if completed else "To do",
        "preview": display_text(item.get("notes"), 160),
        "when": display_text(item.get("due"), 64)[:10],
        "date_only": True,
        "completed": completed,
    }
    if item.get("task_list_title"):
        value["subtitle"] += " · " + display_text(item["task_list_title"], 100)
    return value


def _event(item):
    start, end = item.get("start") or {}, item.get("end") or {}
    start = start if isinstance(start, dict) else {}
    end = end if isinstance(end, dict) else {}
    return {
        "title": display_text(item.get("summary"), 120) or "Untitled event",
        "subtitle": display_text(item.get("location"), 140),
        "preview": display_text(item.get("description"), 160),
        "when": display_text(start.get("dateTime") or start.get("date"), 64),
        "ends_at": display_text(end.get("dateTime"), 64),
        "date_only": bool(start.get("date")),
    }


def _email(item):
    return {
        "title": display_text(item.get("subject"), 120) or "No subject",
        "subtitle": display_text(item.get("from"), 140),
        "preview": display_text(item.get("snippet"), 160),
        "when": _email_time(item),
        "unread": "UNREAD" in (item.get("labels") or []),
    }


def _reminder(item):
    return {
        "title": display_text(item.get("title"), 120) or "Your reminder",
        "subtitle": display_text(item.get("status"), 140).replace("_", " "),
        "preview": display_text(item.get("notes"), 160),
        "when": display_text(item.get("remind_at"), 64),
    }


MAX_ITEMS = 12
ITEM_READERS = {
    "task": ("tasks", _task),
    "event": ("events", _event),
    "email": ("messages", _email),
    "reminder": ("reminders", _reminder),
}


def display_items(kind, action, result):
    key, reader = ITEM_READERS[kind]
    values = [result] if action == "read" else result.get(key, [])
    if not isinstance(values, list):
        return [], 0
    records = [item for item in values if isinstance(item, dict)]
    items = []
    for item in records[:MAX_ITEMS]:
        value = reader(item)
        if item.get("match_type") in {"exact", "keyword", "partial", "similar", "related"}:
            value["match_type"] = item["match_type"]
        items.append(value)
    return items, len(records)
