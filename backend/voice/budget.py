"""Bound prompt history without deleting saved transcripts or splitting tool turns."""

import os
from dataclasses import dataclass

from livekit.agents.llm import ChatContext


def number(name, default, lower, upper, *, integer=False):
    try:
        value = float(os.getenv(name) or default)
    except ValueError:
        raise ValueError(f'{name} must be numeric.') from None
    if not lower <= value <= upper or (integer and not value.is_integer()):
        raise ValueError(f'{name} must be between {lower} and {upper}' + (' and an integer.' if integer else '.'))
    return int(value) if integer else value


def flag(name, default=False):
    value = os.getenv(name, str(default)).strip().lower()
    if value not in {'true', 'false', '1', '0'}:
        raise ValueError(f'{name} must be true or false.')
    return value in {'true', '1'}


@dataclass(frozen=True)
class HistoryBudget:
    max_items: int = 24
    max_chars: int = 12000
    restore_messages: int = 16

    @classmethod
    def from_env(cls):
        return cls(number('ORBIT_LLM_HISTORY_ITEMS', 24, 4, 200, integer=True),
                   number('ORBIT_LLM_HISTORY_CHARS', 12000, 2000, 100000, integer=True),
                   number('ORBIT_MEMORY_RESTORE_MESSAGES', 16, 2, 100, integer=True))

    def prune(self, context):
        instructions, groups = [], []
        for item in context.items:
            if item.type == 'message' and item.role in {'system', 'developer'}:
                instructions.append(item)
                continue
            if not groups or (item.type == 'message' and item.role == 'user'):
                groups.append([])
            groups[-1].append(item)
        selected, count, chars = [], 0, 0
        for group in reversed(groups):
            size = sum(len(item.model_dump_json(exclude_none=True)) for item in group)
            # Keep the newest user request and its complete tool chain even when
            # unusually large; never chop tool arguments, results or pending writes.
            if selected and (count + len(group) > self.max_items or chars + size > self.max_chars):
                break
            selected.insert(0, group)
            count += len(group)
            chars += size
        kept = [*instructions, *(item for group in selected for item in group)]
        # Rebuild public fields only. LiveKit attaches private run/watch caches
        # containing asyncio Futures; deepcopying a live item fails and would
        # also copy session bookkeeping into the request clone.
        return ChatContext([type(item).model_validate(item.model_dump()) for item in kept])
