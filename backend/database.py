"""Shared SQLite connections for Orbit's durable reminder database."""

import json
import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path

from dotenv import load_dotenv

from config import BACKEND_DIR
from services.postgres import connect, database_url


def database_path() -> Path:
    load_dotenv(BACKEND_DIR / ".env")
    path = Path(os.getenv("ORBIT_AUTOMATION_STATE_DB") or "var/automation.sqlite3").expanduser()
    return path if path.is_absolute() else BACKEND_DIR / path


class Database:
    def __init__(self, path: Path, *, dsn=None):
        self.path = Path(path)
        self.dsn = database_url() if dsn is None else dsn
        if not self.dsn:
            self.path.parent.mkdir(parents=True, exist_ok=True)

    @contextmanager
    def connection(self):
        if self.dsn:
            with connect(self.dsn) as db:
                yield db
            return
        db = sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        try:
            with db:
                yield db
        finally:
            db.close()

    @staticmethod
    def audit(db, reminder_id, revision, action, before, after, now):
        db.execute("INSERT INTO reminder_history(reminder_id,revision,action,before_data,after_data,created) VALUES (?,?,?,?,?,?)",
                   (reminder_id, revision, action, json.dumps(before), json.dumps(after), now))
