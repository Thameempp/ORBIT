"""Initialize or upgrade Orbit's local reminder database without placing calls."""

import json

from database import database_path
from services.automation_store import AutomationStore


if __name__ == "__main__":
    store = AutomationStore(database_path())
    with store.connection() as db:
        tables = [row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name")]
        reminders = db.execute("SELECT COUNT(*) FROM automation_notifications").fetchone()[0]
    print(json.dumps({"database": str(store.path), "engine": "sqlite", "initialized": True,
                      "tables": tables, "reminder_count": reminders}, indent=2))
