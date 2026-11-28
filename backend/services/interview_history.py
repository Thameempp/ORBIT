"""Remember question fingerprints, without retaining short interview transcripts."""

import hashlib
import os
import re
import time

from config import BACKEND_DIR
from database import Database

CATEGORIES = ('personal', 'project', 'technical', 'concept', 'logical', 'behavioral')


def fingerprint(question):
    words = re.findall(r'\w+', question.casefold())
    return hashlib.sha256(' '.join(words).encode()).hexdigest()


class InterviewHistory(Database):
    def __init__(self, path=None):
        super().__init__(path or BACKEND_DIR / 'var/interview.sqlite3')
        with self.connection() as db:
            db.execute('CREATE TABLE IF NOT EXISTS interview_questions (fingerprint TEXT PRIMARY KEY, category TEXT NOT NULL, created REAL NOT NULL)')
        os.chmod(self.path, 0o600)

    def remember(self, question, category):
        """Atomically reserve a new question across sessions and worker processes."""
        if category not in CATEGORIES:
            raise ValueError('Choose a supported interview category.')
        with self.connection() as db:
            result = db.execute('INSERT OR IGNORE INTO interview_questions VALUES (?,?,?)',
                                (fingerprint(question), category, time.time()))
        return bool(result.rowcount)

    def counts(self):
        with self.connection() as db:
            return {row['category']: row['count'] for row in db.execute('SELECT category,COUNT(*) AS count FROM interview_questions GROUP BY category')}
