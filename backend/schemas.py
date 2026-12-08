"""Validated reminder API and voice action inputs."""

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator


class ReminderCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    title: str = Field(min_length=1, max_length=200)
    notes: str = Field(default="", max_length=8192)
    remind_at: AwareDatetime


class ReminderRevision(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_revision: int = Field(ge=1)
    sync_google: bool = False


class ReminderUpdate(ReminderRevision):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    title: str | None = Field(default=None, min_length=1, max_length=200)
    notes: str | None = Field(default=None, max_length=8192)
    remind_at: AwareDatetime | None = None

    @model_validator(mode="after")
    def has_change(self):
        fields = self.model_fields_set - {"expected_revision", "sync_google"}
        if not fields or any(getattr(self, key) is None for key in fields):
            raise ValueError("Supply a non-null title, notes or remind_at to update.")
        if self.title is not None and not self.title.strip():
            raise ValueError("Reminder title cannot be blank.")
        return self


class ReminderSnooze(ReminderRevision):
    minutes: int = Field(ge=1, le=43200)
