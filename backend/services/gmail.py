"""Read Gmail messages and create or send plain-text emails."""

import asyncio
import base64
import re
from email.message import EmailMessage
from html.parser import HTMLParser

from services.google_client import GoogleClient, resource_id, result_limit


class _HTMLText(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts = []
        self.hidden = 0

    def handle_starttag(self, tag, attrs):
        if tag in {"script", "style"}:
            self.hidden += 1
        elif tag in {"br", "p", "div", "li"}:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in {"script", "style"}:
            self.hidden = max(0, self.hidden - 1)

    def handle_data(self, data):
        if not self.hidden:
            self.parts.append(data)


def _body(payload):
    """Prefer plain text and ignore attachments, including attached messages."""
    if payload.get("filename"):
        return ""
    mime = payload.get("mimeType", "")
    if mime.startswith("multipart/"):
        parts = [_body(part) for part in payload.get("parts", [])]
        parts = [part for part in parts if part]
        return (parts[0] if mime == "multipart/alternative" else "\n".join(parts)) if parts else ""
    if mime not in {"text/plain", "text/html"}:
        return ""
    data = payload.get("body", {}).get("data", "")
    try:
        text = base64.urlsafe_b64decode(data + "=" * (-len(data) % 4)).decode("utf-8", errors="replace")
    except (ValueError, TypeError):
        return ""
    if mime == "text/html":
        parser = _HTMLText()
        parser.feed(text)
        text = "".join(parser.parts)
    return text


def email_message(message, *, include_body=False):
    payload = message.get("payload", {})
    headers = {h["name"].lower(): h["value"] for h in payload.get("headers", [])}
    result = {"id": message["id"], "thread_id": message.get("threadId"),
              "internal_date": message.get("internalDate"), "labels": message.get("labelIds", []),
              "from": headers.get("from", ""), "to": headers.get("to", ""),
              "subject": headers.get("subject", ""), "date": headers.get("date", ""),
              "snippet": message.get("snippet", "")}
    if include_body:
        text = _body(payload)
        result.update(body=text[:12000], body_truncated=len(text) > 12000)
    return result


def encoded_email(to: str, subject: str, body: str) -> str:
    # One explicit address; reject header injection and guessed address lists.
    if not isinstance(to, str) or len(to) > 254 or not re.fullmatch(r"[^\s@<>,;]+@[^\s@<>,;]+\.[^\s@<>,;]+", to):
        raise ValueError("Specify one valid recipient email address.")
    if not isinstance(subject, str) or not subject.strip() or len(subject) > 998 or any(c in subject for c in "\r\n"):
        raise ValueError("Email subject must be nonempty and contain no newlines.")
    if not isinstance(body, str) or not body.strip() or len(body) > 50000:
        raise ValueError("Email body must contain 1 to 50000 characters.")
    message = EmailMessage()
    message["To"] = to
    message["Subject"] = subject
    message.set_content(body)
    return base64.urlsafe_b64encode(message.as_bytes()).decode()


class GmailService:
    def __init__(self, client: GoogleClient | None = None):
        self.client = client or GoogleClient()

    async def list_messages(self, query="in:inbox", limit=5, page_token=""):
        data = await self.client.request("gmail", "GET", "/messages", params={
            "q": query, "maxResults": result_limit(limit), "pageToken": page_token,
        })
        in_flight = asyncio.Semaphore(5)
        async def metadata(item):
            async with in_flight:
                message = await self.client.request("gmail", "GET", "/messages/" + resource_id(item["id"]), params={"format": "metadata"})
                return email_message(message)
        messages = await asyncio.gather(*(metadata(item) for item in data.get("messages", [])))
        return {"messages": messages, "next_page_token": data.get("nextPageToken")}

    async def read_message(self, message_id: str):
        message = await self.client.request("gmail", "GET", "/messages/" + resource_id(message_id), params={"format": "full"})
        return email_message(message, include_body=True)

    async def create_draft(self, to: str, subject: str, body: str):
        result = await self.client.request("gmail", "POST", "/drafts", body={"message": {"raw": encoded_email(to, subject, body)}})
        return {"draft_id": result["id"], "message_id": result.get("message", {}).get("id"), "status": "draft_created"}

    async def send_email(self, to: str, subject: str, body: str):
        result = await self.client.request("gmail", "POST", "/messages/send", body={"raw": encoded_email(to, subject, body)})
        return {"message_id": result["id"], "thread_id": result.get("threadId"), "status": "sent"}
