"""Gate voice writes on the latest user utterance, never on provider content."""

import json
import re

CREATE = r'add|create|make|schedule|set up'
UPDATE = r'change|edit|move|reschedule|update|rename'
COMPLETE = r'complete|finish|mark'
ACTION_RULES = {
    'create_reminder': CREATE + r'|remind me',
    'update_reminder': UPDATE,
    'snooze_reminder': r'snooze|remind me again',
    'complete_reminder': COMPLETE,
    'cancel_reminder': r'cancel|remove|stop|delete',
    'draft_email': r'draft|write|compose|prepare',
    'send_email': r'send|email',
    'create_google_task': CREATE + r'|remind me',
    'create_google_task_list': CREATE,
    'move_google_task': r'move',
    'update_google_task': UPDATE,
    'complete_google_task': COMPLETE,
    'create_calendar_event': CREATE + r'|book',
    'update_calendar_event': UPDATE,
    'repair_connection': r'fix|repair|refresh|reconnect',
}
START = re.compile(r"^(?:(?:hey|hi) orbit[,.! ]+|please[ ,]+|(?:can|could|would|will) you[ ,]+|i (?:want|need) you to[ ,]+)+")
ADDRESS = re.compile(r"[\w.!#$%&'*+/=?^`{|}~-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}")


def clean(value):
    return ' '.join(value.casefold().split()).strip(' .!?,"\'')


def allowed(name, utterance):
    command = START.sub('', clean(utterance))
    if name == 'end_call':
        return bool(re.fullmatch(r"(?:ok(?:ay)?[ ,]+)?(?:thanks|thank you|bye|goodbye|that's all|nothing else|"
                                 r"end (?:the )?call|hang up|stop (?:the )?call)", command))
    verbs = ACTION_RULES.get(name)
    if verbs is None:
        return True
    return bool(re.match(rf'(?:{verbs})(?:\b|$)', command))


def authorized_args(name, utterance, arguments):
    if not allowed(name, utterance):
        return False
    if name != 'send_email':
        return True
    try:
        values = json.loads(arguments)
        address = clean(values.get('to', ''))
        body = clean(values.get('body', ''))
        subject = clean(values.get('subject', ''))
    except (AttributeError, TypeError, ValueError):
        return False
    addresses = ADDRESS.findall(utterance.casefold())
    spoken = clean(utterance)
    spoken_body = re.search(r'\b(?:saying|with (?:the )?(?:body|message|text)|body)\s*[:,-]?\s+(.+)', spoken)
    if not spoken_body:
        return False
    spoken_subject = re.search(r'\bsubject\s*[:,-]?\s+(.+?)\s*(?:and\s*)?$', spoken[:spoken_body.start()])
    expected_subject = clean(spoken_subject[1]) if spoken_subject else 'orbit message'
    return bool(address and address in addresses and body and body == clean(spoken_body[1]) and subject == expected_subject)


async def filter_tool_calls(source, utterance):
    async for chunk in source:
        if getattr(chunk, 'delta', None) and chunk.delta.tool_calls:
            calls = [call for call in chunk.delta.tool_calls if authorized_args(call.name, utterance, call.arguments)]
            chunk = chunk.model_copy(update={'delta': chunk.delta.model_copy(update={'tool_calls': calls})})
        yield chunk
