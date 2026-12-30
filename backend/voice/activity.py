# Build private tool progress for the authenticated browser participant.
# Store and deliver the same bounded display payload.
import asyncio
import json
import logging

from voice.activity_items import display_items, display_text

ACTIVITY_TOPIC = "orbit.activity"
MAX_RESULT_BYTES = 10_000
MAX_BODY_CHARS = 1_200


def activity_result(kind, action, result, timezone_name, context=None):
    context = context or {}
    if action not in {"list", "read", "search"}:
        return _write_summary(kind, action, result, context)
    if not isinstance(result, dict):
        return None
    items, count = display_items(kind, action, result)
    display = {
        "items": items,
        "count": result.get("total_matches", count) if action == "search" else count,
        "timezone": timezone_name,
        "has_more": count > len(items) or _has_next_page(result),
    }
    scope = display_text(context.get("scope") or result.get("scope"), 100)
    if scope:
        display["scope"] = scope
    if action == "search":
        display.update(_search_details(result))
    if kind == "email" and action == "read":
        display.update(_email_body(result))
    _limit_payload(display)
    return display


def _has_next_page(result):
    return bool(result.get("next_page_token")) or result.get("next_offset") is not None


def _write_summary(kind, action, result, context):
    if kind == "task_list":
        return {"created": bool(result.get("created"))}
    if kind == "task" and action == "move":
        return {
            "scope": "Task list: " + display_text(result.get("task_list_title"), 100),
            "already_in_list": bool(result.get("already_in_list")),
        }
    recipient = display_text(context.get("recipient"), 254)
    return {"recipient": recipient} if recipient else None


def _search_details(result):
    details = {"query": display_text(result.get("query"), 200)}
    if "search_complete" in result:
        details["search_complete"] = bool(result["search_complete"])
    return details


def _email_body(result):
    body = result.get("body")
    if not isinstance(body, str):
        body = ""
    return {
        "body": body[:MAX_BODY_CHARS],
        "body_truncated": len(body) > MAX_BODY_CHARS or bool(result.get("body_truncated")),
    }


def _limit_payload(display):
    items = display["items"]
    while len(items) > 1 and len(json.dumps(display, ensure_ascii=False).encode("utf-8")) > MAX_RESULT_BYTES:
        items.pop()
        display["has_more"] = True


def browser_activity_publisher(room, participant_identity, *, store=None, session_id=None):
    async def publish(event):
        try:
            if store and session_id:
                event = await asyncio.to_thread(store.save_activity, session_id, event)
            await asyncio.wait_for(
                room.local_participant.publish_data(
                    json.dumps(event, ensure_ascii=False),
                    reliable=True,
                    destination_identities=[participant_identity],
                    topic=ACTIVITY_TOPIC,
                ),
                timeout=0.5,
            )
        except Exception:
            # An unavailable visual feed must never retry or prevent a Google write.
            logging.getLogger("orbit.voice").debug("Browser activity delivery unavailable", exc_info=True)

    return publish
