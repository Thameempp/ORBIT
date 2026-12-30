# Named list preparation and moves share a single session write lock.
# Confirm the source task before creating a destination.
from livekit.agents import function_tool

from services.google_auth import GoogleIntegrationError


class GoogleTaskListTools:
    @function_tool
    async def list_google_task_lists(self, page_token: str = "") -> dict:
        """List the owner's Google task lists and their real IDs."""

        async def operation():
            result = await self.tasks.list_task_lists(page_token=page_token)
            self.task_list_titles.update({item["id"]: item["title"] for item in result.get("task_lists", [])})
            return result

        return await self.run(operation)

    @function_tool
    async def create_google_task_list(self, title: str) -> dict:
        """Prepare a named task list/group when requested: reuse an exact existing name or create it if missing. Returns its real ID. Ambiguous duplicate names require clarification."""

        async def operation():
            result = await self.tasks.ensure_task_list(title)
            self.task_list_titles[result["id"]] = result["title"]
            return result

        return await self.run(operation, activity=("task_list", "create", title))

    @function_tool
    async def move_google_task(
        self,
        task_id: str,
        source_task_list_id: str,
        destination_list_name: str,
        destination_task_list_id: str = "",
        create_if_missing: bool = True,
    ) -> dict:
        """Move a requested task to a named list/group using its real task and source-list IDs. Reuses the named destination or creates it when missing unless create_if_missing is false. Supply destination_task_list_id to disambiguate identical names. Never automatically retry an uncertain move."""

        async def operation():
            task = await self.tasks.get_task(task_id, source_task_list_id)
            source = await self.tasks.get_task_list(source_task_list_id)
            destination = await self._destination(
                destination_list_name, destination_task_list_id, create_if_missing
            )
            details = {"task_list_id": destination["id"], "task_list_title": destination["title"]}
            if source["id"] == destination["id"]:
                return {**task, **details, "already_in_list": True}
            moved = await self._move(task_id, source["id"], destination)
            return {**moved, **details}

        return await self.run(operation, activity=("task", "move", "Your task"))

    async def _move(self, task_id, source_id, destination):
        try:
            return await self.tasks.move_task(task_id, source_id, destination["id"])
        except GoogleIntegrationError as error:
            if not destination.get("created"):
                raise
            message = f"Task list {destination['title']!r} was created, but the move is not confirmed. "
            raise GoogleIntegrationError(message + str(error)) from None

    async def _destination(self, name, list_id, create_if_missing):
        if list_id:
            destination = await self.tasks.get_task_list(list_id)
            if name.strip() and _list_name(destination["title"]) != _list_name(name):
                raise ValueError(
                    "The destination ID and name refer to different lists. Ask which list to use."
                )
            return destination
        if not create_if_missing:
            return await self.tasks.ensure_task_list(name, create_if_missing=False)
        prepared = await self.create_google_task_list(name)
        if not prepared["success"]:
            raise GoogleIntegrationError(prepared["error"])
        return prepared["result"]


def _list_name(title):
    return " ".join(title.casefold().split())
