# Google task and list tools within one owner session.
# Task queries use names cached by the list tools for display.
from livekit.agents import RunContext, function_tool

from services.google_tasks import TaskInput
from voice.tool_filler import with_filler


class GoogleTaskTools:
    @function_tool
    async def list_google_tasks(
        self, task_list_id: str = "", limit: int = 10, show_completed: bool = False, page_token: str = ""
    ) -> dict:
        """List a single Google task list. For specific-task or existence questions use search_google_tasks instead. Empty list ID selects the configured default list. Limit 1-20."""
        scope = self.task_list_titles.get(
            task_list_id or self.settings.task_list_id,
            "Selected task list" if task_list_id else "Default task list",
        )
        return await self.run(
            lambda: self.tasks.list_tasks(task_list_id, limit, show_completed, page_token),
            activity=("task", "list", f"Tasks in {scope}"),
            display_context={"scope": scope},
        )

    @function_tool
    async def search_google_tasks(
        self,
        query: str,
        task_list_id: str = "",
        limit: int = 10,
        show_completed: bool = True,
        offset: int = 0,
        include_similar: bool = True,
        ctx: RunContext = None,
    ) -> dict:
        """Find a task by title/notes keywords, including partial names and spelling mistakes by default. Searches ALL task lists and pages unless a real task_list_id is supplied. Includes completed tasks unless show_completed is false. Report match_type honestly: a similar candidate is not an exact match. Ask which task before changing an ambiguous approximate match. Use next_offset for more results; include_similar false requests strict keyword matching."""
        return await with_filler(
            ctx,
            lambda: self.run(
                lambda: self.tasks.search_tasks(
                    query, task_list_id, limit, show_completed, offset, include_similar
                ),
                activity=("task", "search", query),
            ),
        )

    @function_tool
    async def get_google_task(self, task_id: str, task_list_id: str = "") -> dict:
        """Read a task's real current title, notes, due date and status by IDs from search_google_tasks."""
        return await self.run(
            lambda: self.tasks.get_task(task_id, task_list_id), activity=("task", "read", "Your task")
        )

    @function_tool
    async def create_google_task(
        self, title: str, notes: str = "", due_date: str = "", task_list_id: str = ""
    ) -> dict:
        """Create a requested Google task. due_date is YYYY-MM-DD or empty; Google Tasks cannot store a due time."""
        return await self.run(
            lambda: self.tasks.create_task(
                TaskInput(title=title, notes=notes, due_date=due_date or None), task_list_id
            ),
            activity=("task", "create", title),
        )

    @function_tool
    async def update_google_task(
        self,
        task_id: str,
        title: str | None = None,
        notes: str | None = None,
        due_date: str | None = None,
        task_list_id: str = "",
    ) -> dict:
        """Update only requested task fields using IDs from search_google_tasks. Omitted/null fields are preserved from Google. Empty notes/date explicitly clears that field. due_date is YYYY-MM-DD."""
        return await self.run(
            lambda: self.tasks.update_task_fields(
                task_id, task_list_id, title=title, notes=notes, due_date=due_date
            ),
            activity=("task", "update", title or "Your task"),
        )

    @function_tool
    async def complete_google_task(self, task_id: str, task_list_id: str = "") -> dict:
        """Mark a Google task completed when requested, using an ID returned by list_google_tasks."""
        return await self.run(
            lambda: self.tasks.complete_task(task_id, task_list_id),
            activity=("task", "complete", "Your task"),
        )
