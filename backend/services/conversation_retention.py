"""Keep short new conversations in RAM; persist them only once substantial."""

import math
import os
import threading
import time
from dataclasses import dataclass


@dataclass(frozen=True)
class RetentionPolicy:
    min_seconds: float = 60
    min_user_messages: int = 4

    @classmethod
    def from_env(cls):
        try:
            seconds = float(os.getenv('ORBIT_SESSION_MIN_SECONDS') or 60)
            messages = int(os.getenv('ORBIT_SESSION_MIN_USER_MESSAGES') or 4)
        except ValueError:
            raise ValueError('Session retention settings must be numeric.') from None
        if not math.isfinite(seconds) or not 1 <= seconds <= 3600 or not 1 <= messages <= 100:
            raise ValueError('Session retention requires 1-3600 seconds and 1-100 user messages.')
        return cls(seconds, messages)

    def qualifies(self, *, user_messages, first_input, latest, any_user=False):
        return user_messages >= self.min_user_messages or (any_user and first_input is not None and latest - first_input >= self.min_seconds)


class SessionMemory:
    """One worker owns this transient buffer; no short transcript is written to disk."""
    def __init__(self, store, session_id, *, policy=None):
        self.store, self.session_id = store, session_id
        self.conversation_id = store.session_conversation(session_id)
        self.policy = policy or RetentionPolicy.from_env()
        self.messages, self.activities = {}, {}
        self.first_input = self.turn_started = None
        self.retained = store.is_retained(self.conversation_id)
        self.lock = threading.RLock()

    def __getattr__(self, name):
        return getattr(self.store, name)

    def note_input_started(self, created_at):
        with self.lock:
            self.turn_started = created_at

    def _flush(self):
        self.store.commit_session_memory(self.session_id, list(self.messages.values()),
                                         list(self.activities.values()), first_input=self.first_input)
        self.retained = True
        self.messages.clear()
        self.activities.clear()

    def add_message(self, session_id, item_id, role, text, *, created_at=None, interrupted=False, provisional=False):
        if role not in {'user', 'assistant'} or not text or not text.strip():
            return
        with self.lock:
            if self.retained or self.store.is_retained(self.conversation_id):
                if self.messages or self.activities:
                    self._flush()
                self.retained = True
                return self.store.add_message(session_id, item_id, role, text, created_at=created_at,
                                               interrupted=interrupted, provisional=provisional)
            now = time.time() if created_at is None else created_at
            if role == 'user':
                start = min(now, self.turn_started) if self.turn_started is not None else now
                self.first_input = start if self.first_input is None else min(self.first_input, start)
                if not provisional:
                    self.messages = {key: item for key, item in self.messages.items()
                                     if not (item['provisional'] and item['created_at'] <= now + 0.05)}
                    self.turn_started = None
            self.messages[item_id] = dict(item_id=item_id, role=role, text=text, created_at=now,
                                          interrupted=interrupted, provisional=provisional)
            users = [item for item in self.messages.values() if item['role'] == 'user']
            latest = max(item['created_at'] for item in self.messages.values())
            if self.policy.qualifies(user_messages=sum(not item['provisional'] for item in users),
                                     first_input=self.first_input, latest=latest, any_user=bool(users)):
                self._flush()

    def save_activity(self, session_id, event):
        with self.lock:
            if self.retained or self.store.is_retained(self.conversation_id):
                if self.messages or self.activities:
                    self._flush()
                self.retained = True
                return self.store.save_activity(session_id, event)
            existing = self.activities.get(event['id'])
            if existing and (existing['status'] in {'succeeded', 'failed'} or
                             (existing['status'] == 'uncertain' and event['status'] == 'running')):
                return existing
            now = time.time() * 1000
            public = {**event, 'started_at': existing['started_at'] if existing else now}
            if event['status'] != 'running':
                public['finished_at'] = now
            self.activities[event['id']] = public
            return public

    def close_session(self, session_id):
        with self.lock:
            if (self.messages or self.activities) and self.store.is_retained(self.conversation_id):
                self._flush()
            self.messages.clear()
            self.activities.clear()
            self.store.close_session(session_id, final=True)
