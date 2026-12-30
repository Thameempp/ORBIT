# Local phone reminders share the voice session's write lock.
# The service checks revisions and runs in a worker thread.
from livekit.agents import function_tool

from schemas import ReminderCreate, ReminderUpdate


class ReminderTools:
    @function_tool
    async def create_reminder(self, title: str, remind_at: str, notes: str = "") -> dict:
        """Save a new phone reminder. remind_at must be a future ISO 8601 timestamp with UTC offset. Does not change Google deadlines."""
        return await self.local(
            lambda service: service.create(ReminderCreate(title=title, remind_at=remind_at, notes=notes)),
            activity=("reminder", "create", title),
        )

    @function_tool
    async def list_reminders(
        self, query: str = "", status: str = "", limit: int = 20, offset: int = 0
    ) -> dict:
        """Search saved reminders by text and optional status: scheduled, connecting, in_call, notified, completed, canceled, failed, uncertain or expired. Returns IDs and revisions."""
        return await self.local(
            lambda service: service.list(query=query, status=status or None, limit=limit, offset=offset),
            activity=("reminder", "list", "Your reminders"),
        )

    @function_tool
    async def get_reminder(self, reminder_id: str) -> dict:
        """Read a saved phone reminder's current time, status and revision before changing it."""
        return await self.local(
            lambda service: service.get(reminder_id), activity=("reminder", "read", "Your reminder")
        )

    @function_tool
    async def update_reminder(
        self,
        reminder_id: str,
        expected_revision: int,
        remind_at: str = "",
        title: str | None = None,
        notes: str | None = None,
    ) -> dict:
        """Update a saved reminder's phone-call time, title or notes. Use its latest revision. Include a UTC offset with remind_at; omitted fields are preserved."""
        fields = {"remind_at": remind_at or None, "title": title, "notes": notes}
        changes = {key: value for key, value in fields.items() if value is not None}
        return await self.local(
            lambda service: service.update(
                reminder_id, ReminderUpdate(expected_revision=expected_revision, **changes)
            ),
            activity=("reminder", "update", title or "Your reminder"),
        )

    @function_tool
    async def snooze_reminder(self, reminder_id: str, expected_revision: int, minutes: int) -> dict:
        """Reschedule the existing reminder to a number of minutes from now. Fetch its latest revision first; do not create a duplicate reminder."""
        return await self.local(
            lambda service: service.change(
                reminder_id, expected_revision=expected_revision, action="snooze", minutes=minutes
            ),
            activity=("reminder", "snooze", "Your reminder"),
        )

    @function_tool
    async def complete_reminder(self, reminder_id: str, expected_revision: int) -> dict:
        """Mark one local reminder completed so it will not call again. Does not change the Google task itself."""
        return await self.local(
            lambda service: service.change(
                reminder_id, expected_revision=expected_revision, action="complete"
            ),
            activity=("reminder", "complete", "Your reminder"),
        )

    @function_tool
    async def cancel_reminder(self, reminder_id: str, expected_revision: int) -> dict:
        """Cancel a saved reminder, using its latest revision. An already connected call may continue."""
        return await self.local(
            lambda service: service.change(reminder_id, expected_revision=expected_revision, action="cancel"),
            activity=("reminder", "cancel", "Your reminder"),
        )
