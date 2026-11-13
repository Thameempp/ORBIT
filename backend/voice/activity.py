"""Private, best-effort tool progress for the authenticated browser participant."""

import asyncio
import json
import logging
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime

ACTIVITY_TOPIC = "orbit.activity"


def _text(value, limit):
    return " ".join(value.split())[:limit] if isinstance(value, str) else ""


def _email_time(item):
    try:
        if item.get("internal_date"):
            return datetime.fromtimestamp(int(item["internal_date"]) / 1000, timezone.utc).isoformat()
        if item.get("date"):
            return parsedate_to_datetime(item["date"]).isoformat()
    except (ValueError, TypeError, OverflowError, OSError):
        pass
    return ""


def activity_result(kind, action, result, timezone_name, context=None):
    """Bounded display data only; omit resource IDs, attachments and raw payloads."""
    if action not in {"list", "read", "search"}:
        if kind == "task_list":
            return {"created": bool(result.get("created"))}
        if kind == "task" and action == "move":
            return {"scope": "Task list: " + _text(result.get("task_list_title"), 100),
                    "already_in_list": bool(result.get("already_in_list"))}
        recipient = _text((context or {}).get("recipient"), 254)
        return {"recipient": recipient} if recipient else None
    if not isinstance(result, dict):
        return None
    key = {"task": "tasks", "event": "events", "email": "messages", "reminder": "reminders"}[kind]
    values = result.get(key, []) if action in {"list", "search"} else [result]
    values = values if isinstance(values, list) else []
    values = [item for item in values if isinstance(item, dict)]
    items = []
    for item in values[:12]:
        if kind == "task":
            value = {"title": _text(item.get("title"), 120) or "Untitled task",
                     "subtitle": "Completed" if item.get("status") == "completed" else "To do",
                     "preview": _text(item.get("notes"), 160),
                     "when": _text(item.get("due"), 64)[:10], "date_only": True,
                     "completed": item.get("status") == "completed"}
            if item.get("task_list_title"):
                value["subtitle"] += " · " + _text(item["task_list_title"], 100)
        elif kind == "event":
            start, end = item.get("start") or {}, item.get("end") or {}
            start = start if isinstance(start, dict) else {}
            end = end if isinstance(end, dict) else {}
            value = {"title": _text(item.get("summary"), 120) or "Untitled event",
                     "subtitle": _text(item.get("location"), 140),
                     "preview": _text(item.get("description"), 160),
                     "when": _text(start.get("dateTime") or start.get("date"), 64),
                     "ends_at": _text(end.get("dateTime"), 64), "date_only": bool(start.get("date"))}
        elif kind == "email":
            value = {"title": _text(item.get("subject"), 120) or "No subject",
                     "subtitle": _text(item.get("from"), 140),
                     "preview": _text(item.get("snippet"), 160), "when": _email_time(item),
                     "unread": "UNREAD" in (item.get("labels") or [])}
        else:
            value = {"title": _text(item.get("title"), 120) or "Your reminder",
                     "subtitle": _text(item.get("status"), 140).replace("_", " "),
                     "preview": _text(item.get("notes"), 160), "when": _text(item.get("remind_at"), 64)}
        if item.get('match_type') in {'exact', 'keyword', 'partial', 'similar', 'related'}:
            value['match_type'] = item['match_type']
        items.append(value)
    display = {"items": items, "count": result.get("total_matches", len(values)) if action == "search" else len(values), "timezone": timezone_name,
               "has_more": len(values) > len(items) or bool(result.get("next_page_token")) or result.get("next_offset") is not None}
    scope = _text((context or {}).get("scope") or result.get("scope"), 100)
    if scope:
        display["scope"] = scope
    if action == "search":
        display["query"] = _text(result.get("query"), 200)
        if 'search_complete' in result:
            display['search_complete'] = bool(result['search_complete'])
    if kind == "email" and action == "read":
        body = result.get("body") if isinstance(result.get("body"), str) else ""
        display["body"] = body[:1200]
        display["body_truncated"] = len(body) > 1200 or bool(result.get("body_truncated"))
    while len(items) > 1 and len(json.dumps(display, ensure_ascii=False).encode("utf-8")) > 10000:
        items.pop()
        display["has_more"] = True
    return display


def browser_activity_publisher(room, participant_identity, *, store=None, session_id=None):
    async def publish(event):
        try:
            if store and session_id:
                event = await asyncio.to_thread(store.save_activity, session_id, event)
            await asyncio.wait_for(room.local_participant.publish_data(
                json.dumps(event, ensure_ascii=False), reliable=True,
                destination_identities=[participant_identity], topic=ACTIVITY_TOPIC,
            ), timeout=0.5)
        except Exception:
            # An unavailable visual feed must never retry or prevent a Google write.
            logging.getLogger("orbit.voice").debug("Browser activity delivery unavailable", exc_info=True)
    return publish
