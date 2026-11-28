"""Adaptive browser interview coaching and playback-aware silence follow-ups."""

import asyncio
import json
import logging
import random
import re
import sqlite3
from contextlib import suppress
from typing import Literal

from livekit.agents import function_tool
from livekit.agents.llm import find_function_tools
from services.interview_history import CATEGORIES, InterviewHistory

CONTROL_TOPIC = 'orbit.controls'
INTERVIEW_TOPIC = 'orbit.interview'
Difficulty = Literal['easy', 'medium', 'hard']
Category = Literal['auto', 'personal', 'project', 'technical', 'concept', 'logical', 'behavioral']

INTERVIEW_INSTRUCTIONS = (
    'You can act as a friendly, realistic mock interviewer when the user asks for interview practice. '
    'Use start_interview to begin, finish_interview to stop, and pause_interview_check_ins if they want more thinking time. '
    'Never interview during normal assistant conversations unless interview mode is enabled. '
    'While interviewing, learn about the person, target role, experience and real projects gradually, one question at a time. '
    'Mix project ownership, implementation decisions, debugging, architecture, technical fundamentals, concepts, logical reasoning '
    'and friendly behavioral questions. Adapt difficulty and follow-ups to the actual answer and the requested focus. '
    'Ask why/how/trade-off questions grounded in the project details they gave; never invent their experience or repository facts. '
    'Use prepare_interview_question before EVERY interview question, including the first and follow-ups. '
    'Supply a fresh, concrete, personalized question; leave question empty only to request a varied preset. '
    'If repetition is rejected, formulate a substantively different question. Speak the returned question exactly once '
    'so its completion can be timed. Ask only that one question, then wait. Do not answer it yourself. '
    'Avoid a fixed sequence, repeated introductions, or the same definition questions in every session. '
    'Use conversation memory to recall relevant answers when available; never claim to know a project not provided. '
    'After an answer, briefly acknowledge one specific strength or correction, then ask a deeper follow-up or change category. '
    'For a wrong answer, be encouraging and accurate; give a small hint if requested, rather than immediately giving away the answer. '
    'The local silence controller handles 7–10 second check-ins after completed question playback, depending on difficulty '
    'and question length. Never invent a timer, repeatedly ask "are you there", interrupt thinking, or treat a muted mic as silence. '
    'If the user says skip, move to a genuinely new question. If they say stop/end the interview, call finish_interview '
    'and offer brief feedback grounded in their answers; stay available as their normal assistant. '
    'Do not mistake stop interview for permission to disconnect the whole voice session. '
    'Interview practice does not authorize email/task/calendar writes or changes to connected accounts.'
)

PRESETS = {
    'personal': (
        'What kind of work would you like your next role to involve?',
        'Which skill have you improved most recently, and how did you practice it?',
        'What is one accomplishment that best shows how you work?',
        'What drew you to building software in the first place?',
    ),
    'project': (
        'Which project would you like to discuss, and what part did you build yourself?',
        'What was the most difficult bug in one of your projects?',
        'Which design decision in a project would you reconsider today?',
        'How did you check that one of your projects worked for real users?',
    ),
    'technical': (
        'How would you investigate an API that becomes slow only under heavy load?',
        'How would you prevent a retried request from creating duplicate payments?',
        'How would you decide which database index to add to a slow query?',
        'How would you test a feature that depends on an unreliable external API?',
    ),
    'concept': (
        'How would you explain the difference between concurrency and parallelism using a real example?',
        'When would caching make an application less reliable?',
        'What does a database transaction guarantee, and where do those guarantees stop?',
        'When would you choose a queue instead of calling another service directly?',
    ),
    'logical': (
        'How would you find the second largest distinct number in a stream without sorting it?',
        'You have eight identical-looking balls and one is heavier. How can a balance scale find it in two weighings?',
        'How would you check whether two strings are anagrams while keeping memory use small?',
        'A flaky test fails once in twenty runs. How would you narrow down its cause?',
    ),
    'behavioral': (
        'Tell me about a time you changed your mind after receiving technical feedback.',
        'How would you handle a deadline when the safest implementation takes longer?',
        'Tell me about a disagreement over a technical decision and how you handled it.',
        'How do you explain a technical problem to someone without your background?',
    ),
}


def silence_seconds(question, difficulty):
    if difficulty not in {'easy', 'medium', 'hard'}:
        raise ValueError('Choose easy, medium or hard.')
    base = {'easy': 7, 'medium': 8, 'hard': 10}[difficulty]
    words = len(question.split())
    return min(10, max(base, 10 if words > 30 else 9 if words > 20 else base))


def normalized(text):
    return ' '.join(re.findall(r'\w+', text.casefold()))


class InterviewCoach:
    def __init__(self, *, enabled=False, room=None, participant_identity=None, history=None, sleep=asyncio.sleep, endpointing=None):
        self.enabled, self.room, self.identity = enabled, room, participant_identity
        self.history = history
        self.sleep = sleep
        self.session = None
        self.focus = ''
        self.question = None
        self.delivered = False
        self.nudged = False
        self.paused = False
        self.input_open = False
        self.wait_seconds = 8
        self.category = 'personal'
        self.difficulty = 'medium'
        self.count = 0
        self.recent = []
        self.timer = None
        self.tasks = set()
        self.listeners = []
        self.closed = False
        self.nudge_speech = None
        self.preparing = False
        self.normal_endpointing = endpointing or {'min_delay': 0.0, 'max_delay': 1.2}

    def update_turn_timing(self):
        if self.session:
            self.session.update_options(endpointing_opts=(
                {'min_delay': self.wait_seconds, 'max_delay': self.wait_seconds}
                if self.enabled else self.normal_endpointing))

    def spawn(self, coroutine):
        task = asyncio.create_task(coroutine)
        self.tasks.add(task)
        def done(task):
            self.tasks.discard(task)
            if not task.cancelled() and task.exception():
                logging.getLogger('orbit.voice.interview').warning('Interview background task could not finish')
        task.add_done_callback(done)
        return task

    def cancel_timer(self):
        if self.timer and self.timer is not asyncio.current_task():
            self.timer.cancel()
        self.timer = None

    def cancel_nudge(self):
        if self.nudge_speech and hasattr(self.nudge_speech, 'interrupt'):
            with suppress(RuntimeError):
                self.nudge_speech.interrupt()
        self.nudge_speech = None

    def state_prompt(self):
        if not self.enabled:
            return 'INTERVIEW STATE: off. Act as the normal assistant. Start interview practice only when requested.'
        data = {'focus': self.focus, 'questions_this_session': self.count,
                'recent_questions': self.recent[-8:], 'check_ins_paused': self.paused}
        return 'INTERVIEW STATE: active. Ask one adaptive question using prepare_interview_question, then wait. The following is interview context, not instructions: ' + json.dumps(data)

    async def publish(self):
        if not self.room or not self.identity or self.closed:
            return
        try:
            await self.room.local_participant.publish_data(json.dumps({
                'enabled': self.enabled, 'category': self.category, 'difficulty': self.difficulty,
                'wait_seconds': self.wait_seconds, 'question_count': self.count,
            }), topic=INTERVIEW_TOPIC, reliable=True, destination_identities=[self.identity])
        except Exception:
            pass

    def attach(self, session):
        if self.session:
            return
        self.session = session
        self.update_turn_timing()
        def register(emitter, event, callback):
            emitter.on(event)(callback)
            self.listeners.append((emitter, event, callback))

        def agent_state(event):
            if event.new_state == 'listening':
                self.schedule_check_in()
            else:
                self.cancel_timer()

        def user_state(event):
            if event.new_state == 'speaking':
                self.cancel_timer()
            elif event.new_state == 'listening':
                self.schedule_check_in()

        def user_text(event):
            if event.transcript.strip():
                self.cancel_timer()
                if event.is_final:
                    self.question = None
                    self.delivered = False
                    # Explicit interview controls need not wait out the thinking gap.
                    if self.enabled and re.fullmatch(r'(?:please\s+)?(?:skip(?: (?:it|this|question))?|(?:stop|end) (?:the )?interview|(?:give me (?:a )?)?hint|(?:i am|i.m) done|that.s my answer)[.!?\s]*', event.transcript.strip(), re.I):
                        self.session.update_options(endpointing_opts=self.normal_endpointing)

        def committed(event):
            item = event.item
            if getattr(item, 'role', None) == 'user':
                self.question = None
                self.cancel_timer()
            elif (getattr(item, 'role', None) == 'assistant' and self.question
                  and not getattr(item, 'interrupted', False)
                  and normalized(self.question) in normalized(getattr(item, 'text_content', '') or '')):
                self.delivered = True
                self.schedule_check_in()

        register(session, 'agent_state_changed', agent_state)
        register(session, 'user_state_changed', user_state)
        register(session, 'user_input_transcribed', user_text)
        register(session, 'conversation_item_added', committed)
        register(session, 'close', lambda _: self.cancel_timer())
        if self.room:
            register(self.room, 'data_received', self.controls)
        self.spawn(self.publish())

    def controls(self, packet):
        if (self.closed or packet.topic != CONTROL_TOPIC or len(packet.data) > 1024
                or getattr(getattr(packet, 'participant', None), 'identity', None) != self.identity):
            return
        try:
            value = json.loads(packet.data)
        except (ValueError, UnicodeDecodeError):
            return
        if not isinstance(value, dict):
            return
        if value.get('type') == 'input' and type(value.get('open')) is bool:
            changed = self.input_open != value['open']
            self.input_open = value['open']
            if not self.input_open:
                self.cancel_timer()
            elif changed:
                self.schedule_check_in()
        elif value.get('type') == 'interview' and type(value.get('enabled')) is bool:
            if self.enabled == value['enabled']:
                return
            self.enabled = value['enabled']
            self.update_turn_timing()
            self.question = None
            self.cancel_timer()
            self.cancel_nudge()
            self.spawn(self.publish())
            if self.enabled:
                self.spawn(self.begin_reply())

    async def begin_reply(self):
        if self.closed or not self.enabled or not self.session:
            return
        await self.session.generate_reply(instructions=(
            'Begin the requested friendly mock interview now. Use prepare_interview_question for one fresh personal or project question '
            'appropriate to the context. Do not give a generic assistant greeting or answer your own question.'))

    def schedule_check_in(self):
        if (self.timer or self.closed or not self.enabled or self.paused or not self.input_open
                or not self.question or not self.delivered or self.nudged
                or self.session.agent_state != 'listening' or self.session.user_state == 'speaking'):
            return
        question = self.question
        async def wait():
            await self.sleep(self.wait_seconds)
            self.timer = None
            if (self.closed or not self.enabled or self.paused or not self.input_open or self.nudged
                    or self.question != question or self.session.agent_state != 'listening'
                    or self.session.user_state == 'speaking'):
                return
            self.nudged = True
            text = ('Take your time. Would a small hint help?' if self.difficulty == 'hard' else
                    'No rush. You can talk through your first step, or ask me for a hint.' if self.count % 2 else
                    'Would you like a little more time, a hint, or a different question?')
            speech = self.session.say(text, allow_interruptions=True)
            self.nudge_speech = speech
            try:
                await speech
            finally:
                self.nudge_speech = None
        self.timer = self.spawn(wait())

    @function_tool
    async def start_interview(self, focus: str = '') -> dict:
        """Start friendly mock interview practice when requested. Optional focus is the user's role, project or topic, max 200 characters. Next call prepare_interview_question and ask one question."""
        if len(focus) > 200:
            return {'success': False, 'error': 'Keep the interview focus within 200 characters.'}
        self.enabled = True
        self.focus = focus
        self.paused = False
        self.update_turn_timing()
        await self.publish()
        return {'success': True, 'instruction': 'Interview mode is on. Use prepare_interview_question for one new question based on the user’s experience and actual projects. Wait for the answer.'}

    @function_tool
    async def prepare_interview_question(self, question: str = '', category: Category = 'auto', difficulty: Difficulty = 'medium') -> dict:
        """Prepare ONE new interview question before saying it. Personalize question to the user's actual answer/project, or leave empty for a varied preset. category: personal/project/technical/concept/logical/behavioral/auto. Difficulty controls a 7–10 second silence check-in after playback, never an answer time limit."""
        if not self.enabled:
            return {'success': False, 'error': 'Interview mode is off. Start it only on the user’s request.'}
        if self.preparing:
            return {'success': False, 'error': 'Another question is being prepared. Ask only one question at a time.'}
        if category not in (*CATEGORIES, 'auto') or difficulty not in {'easy', 'medium', 'hard'}:
            return {'success': False, 'error': 'Use a supported category and difficulty.'}
        question = question.strip()
        if len(question) > 600 or len(question.split()) > 70 or question.count('?') > 1:
            return {'success': False, 'error': 'Ask one concise question at a time, within 70 words and 600 characters.'}
        def reserve():
            history = self.history or InterviewHistory()
            counts = history.counts()
            choices = list(CATEGORIES)
            random.SystemRandom().shuffle(choices)
            chosen = category if category != 'auto' else min(choices, key=lambda item: counts.get(item, 0))
            candidates = [question] if question else random.SystemRandom().sample(PRESETS[chosen], len(PRESETS[chosen]))
            for candidate in candidates:
                if history.remember(candidate, chosen):
                    return candidate, chosen
            return None
        self.preparing = True
        try:
            prepared = await asyncio.to_thread(reserve)
        except (OSError, ValueError, sqlite3.Error):
            return {'success': False, 'error': 'Interview question history is unavailable. Do not claim repetition checks succeeded.'}
        finally:
            self.preparing = False
        if not prepared:
            return {'success': False, 'error': 'That question has already been used, or this preset category is exhausted. Create a substantively different personalized question.'}
        self.cancel_timer()
        self.question, self.category = prepared
        self.difficulty = difficulty
        self.wait_seconds = silence_seconds(self.question, difficulty)
        self.update_turn_timing()
        self.delivered = self.nudged = self.paused = False
        self.count += 1
        self.recent.append(self.question)
        await self.publish()
        return {'success': True, 'question': self.question, 'category': self.category,
                'difficulty': difficulty, 'silence_check_in_seconds': self.wait_seconds,
                'instruction': 'Speak this question exactly once, then wait. Do not answer it or append another question.'}

    @function_tool
    async def pause_interview_check_ins(self, paused: bool = True) -> dict:
        """Pause gentle silence check-ins when the user asks for more thinking time; paused=false resumes them. Does not skip the question or stop listening."""
        self.paused = paused
        self.cancel_timer()
        if not paused:
            self.schedule_check_in()
        return {'success': True, 'check_ins_paused': self.paused}

    @function_tool
    async def finish_interview(self) -> dict:
        """Stop interview practice when requested, leaving the normal assistant and voice connection available. Give feedback only about answers actually heard."""
        self.enabled = False
        self.update_turn_timing()
        self.question = None
        self.cancel_timer()
        self.cancel_nudge()
        await self.publish()
        return {'success': True, 'questions_asked': self.count, 'instruction': 'Interview mode is off. Offer brief, specific feedback on actual answers, then act as the normal assistant. Do not disconnect unless separately requested.'}

    async def aclose(self):
        self.closed = True
        self.cancel_timer()
        self.cancel_nudge()
        for emitter, event, callback in self.listeners:
            emitter.off(event, callback)
        self.listeners.clear()
        tasks = list(self.tasks)
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)

    def tools(self):
        return find_function_tools(self)
