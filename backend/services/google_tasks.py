"""Google Tasks actions. Task due dates have no time-of-day component."""

import asyncio
import re
import unicodedata
from datetime import date

from pydantic import BaseModel, ConfigDict, Field

from services.google_client import GoogleClient, resource_id, result_limit
from services.google_auth import GoogleIntegrationError
from services.search_matching import search_match


def _search_words(value):
    words = re.findall(r"\w+", unicodedata.normalize("NFKC", value).casefold())
    ignored = {"a", "an", "the", "task", "tasks", "based", "for", "of", "to", "in", "by", "and", "or"}
    aliases = {"coding": "code", "programming": "code"}
    return {aliases.get(word, word) for word in words if word not in ignored}


class TaskInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    title: str = Field(min_length=1, max_length=1024)
    notes: str = Field(default="", max_length=8192)
    due_date: date | None = None


class TaskListInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    title: str = Field(min_length=1, max_length=1024)


def _list_name(value):
    return " ".join(unicodedata.normalize("NFKC", value).casefold().split())


def task_result(item):
    return {key: item[key] for key in ("id", "title", "notes", "status", "due", "completed", "webViewLink") if key in item}


class GoogleTasksService:
    def __init__(self, client: GoogleClient | None = None):
        self.client = client or GoogleClient()
        self._list_creation_lock = asyncio.Lock()

    def path(self, task_list_id=""):
        return "/lists/" + resource_id(task_list_id or self.client.settings.task_list_id) + "/tasks"

    async def list_task_lists(self, limit=20, page_token=""):
        result = await self.client.request("tasks", "GET", "/users/@me/lists", params={"maxResults": result_limit(limit), "pageToken": page_token})
        return {"task_lists": [{"id": x["id"], "title": x["title"]} for x in result.get("items", [])], "next_page_token": result.get("nextPageToken")}

    async def get_task_list(self, task_list_id):
        result = await self.client.request("tasks", "GET", "/users/@me/lists/" + resource_id(task_list_id))
        return {"id": result["id"], "title": result["title"]}

    async def ensure_task_list(self, title, create_if_missing=True):
        title = TaskListInput(title=title).title
        async with self._list_creation_lock:
            token, seen, matches = "", set(), []
            while True:
                page = await self.list_task_lists(20, token)
                matches.extend(item for item in page.get("task_lists", []) if _list_name(item["title"]) == _list_name(title))
                token = page.get("next_page_token")
                if not token:
                    break
                if token in seen:
                    raise GoogleIntegrationError("Google repeated a task-list page token; no list was created.")
                seen.add(token)
            if len(matches) > 1:
                raise ValueError("Several task lists have that name. Ask which list to use and provide its real ID.")
            if matches:
                return {**matches[0], "created": False}
            if not create_if_missing:
                raise ValueError("No task list has that name. Ask whether to create it.")
            result = await self.client.request("tasks", "POST", "/users/@me/lists", body={"title": title})
            return {"id": result["id"], "title": result["title"], "created": True}

    async def get_task(self, task_id, task_list_id=""):
        return task_result(await self.client.request("tasks", "GET", self.path(task_list_id) + "/" + resource_id(task_id)))

    async def move_task(self, task_id, source_task_list_id, destination_task_list_id):
        resource_id(destination_task_list_id)
        result = await self.client.request("tasks", "POST", self.path(source_task_list_id) + "/" + resource_id(task_id) + "/move",
                                           params={"destinationTasklist": destination_task_list_id.strip()})
        return task_result(result)

    async def list_tasks(self, task_list_id="", limit=10, show_completed=False, page_token=""):
        result = await self.client.request("tasks", "GET", self.path(task_list_id), params={
            "maxResults": result_limit(limit), "showCompleted": str(show_completed).lower(),
            "showHidden": str(show_completed).lower(), "pageToken": page_token,
        })
        return {"tasks": [task_result(x) for x in result.get("items", [])], "next_page_token": result.get("nextPageToken")}

    async def search_tasks(self, query, task_list_id="", limit=10, show_completed=True, offset=0, include_similar=True):
        """Search titles and notes across every page of every selected task list."""
        if not isinstance(query, str) or not query.strip() or len(query) > 200:
            raise ValueError("Provide 1-200 characters of task search keywords.")
        result_limit(limit)
        if isinstance(offset, bool) or not isinstance(offset, int) or not 0 <= offset <= 100000:
            raise ValueError("Task search offset must be between 0 and 100000.")
        terms = _search_words(query)
        if not terms:
            raise ValueError("Include a task title or topic in the search.")

        async def pages(fetch, key):
            token, seen, items = "", set(), []
            while True:
                page = await fetch(token)
                items.extend(page.get(key, []))
                token = page.get("next_page_token")
                if not token:
                    return items
                if token in seen:
                    raise GoogleIntegrationError("Google repeated a task page token; the search could not be completed.")
                seen.add(token)

        lists = ([{"id": task_list_id, "title": "Selected task list"}] if task_list_id else
                 await pages(lambda token: self.list_task_lists(20, token), "task_lists"))
        semaphore = asyncio.Semaphore(3)

        async def search_list(task_list):
            async with semaphore:
                tasks = await pages(lambda token: self.list_tasks(task_list["id"], 20, show_completed, token), "tasks")
            matches = []
            for task in tasks:
                if task.get("deleted") or (not show_completed and task.get("status") == "completed"):
                    continue
                title = str(task.get("title") or "")
                match = search_match(query, title, task.get('notes') or '', include_similar=include_similar,
                                     ignored={"a", "an", "the", "task", "tasks", "based", "for", "of", "to", "in", "by", "and", "or"})
                if match:
                    matches.append((match['match_score'], {**task, **match,
                        "task_list_id": task_list["id"], "task_list_title": task_list["title"]}))
            return matches

        groups = await asyncio.gather(*(search_list(task_list) for task_list in lists))
        matches, seen = [], set()
        for score, task in (item for group in groups for item in group):
            key = (task["task_list_id"], task.get("id"))
            if key not in seen:
                seen.add(key)
                matches.append((score, task))
        matches.sort(key=lambda item: (-item[0], str(item[1].get("title", "")).casefold()))
        total = len(matches)
        return {"tasks": [task for _, task in matches[offset:offset + limit]],
                "query": query.strip(), "scope": "Selected task list" if task_list_id else "All task lists",
                "total_matches": total, "exact_matches": sum(task['match_type'] == 'exact' for _, task in matches),
                "search_complete": True, "next_offset": offset + limit if offset + limit < total else None}

    async def create_task(self, task: TaskInput, task_list_id=""):
        body = {"title": task.title, "notes": task.notes}
        if task.due_date:
            body["due"] = task.due_date.isoformat() + "T00:00:00Z"
        return task_result(await self.client.request("tasks", "POST", self.path(task_list_id), body=body))

    async def update_task(self, task_id: str, task: TaskInput, task_list_id=""):
        body = {"title": task.title, "notes": task.notes,
                "due": task.due_date.isoformat() + "T00:00:00Z" if task.due_date else None}
        return task_result(await self.client.request("tasks", "PATCH", self.path(task_list_id) + "/" + resource_id(task_id), body=body))

    async def update_task_fields(self, task_id, task_list_id="", *, title=None, notes=None, due_date=None):
        current = await self.get_task(task_id, task_list_id)
        selected_due = (current.get("due") or "")[:10] if due_date is None else due_date
        task = TaskInput(title=current.get("title", "") if title is None else title,
                         notes=current.get("notes", "") if notes is None else notes,
                         due_date=selected_due or None)
        return await self.update_task(task_id, task, task_list_id)

    async def complete_task(self, task_id: str, task_list_id=""):
        return task_result(await self.client.request("tasks", "PATCH", self.path(task_list_id) + "/" + resource_id(task_id), body={"status": "completed"}))
