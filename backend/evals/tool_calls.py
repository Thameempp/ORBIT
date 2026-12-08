"""Score first-tool and required-argument selection without executing actions."""

import argparse
import asyncio
import json
import re
import sys
from datetime import datetime
from pathlib import Path

from dotenv import load_dotenv
from livekit.agents.llm import ChatContext, find_function_tools

from config import BACKEND_DIR
from services.google_auth import GoogleSettings
from voice.connection_tools import CONNECTION_INSTRUCTIONS, ConnectionVoiceTools
from voice.github_tools import GITHUB_INSTRUCTIONS, github_tools_for_browser
from voice.google_tools import GOOGLE_INSTRUCTIONS, GoogleVoiceTools
from voice.llm import create_voice_llm
from voice.tool_access import allowed, authorized_args

FIXTURE = Path(__file__).with_name('utterances.jsonl')


def normalized(value):
    if isinstance(value, str):
        value = re.sub(r'\s+', ' ', value.strip()).casefold().rstrip('.')
        if 't' in value:
            try:
                return datetime.fromisoformat(value.replace('z', '+00:00').replace('t', 'T', 1))
            except ValueError:
                pass
    return value


def validate_cases(cases, tools):
    names = {tool.id for tool in tools}
    for case in cases:
        if case['tool'] not in names or not authorized_args(case['tool'], case['utterance'], json.dumps(case['arguments'])):
            raise ValueError(f"Case {case['id']} expects an unavailable or unauthorized tool.")


def score(case, call):
    if not call or call.name != case['tool']:
        return False, False
    found = json.loads(call.arguments)
    return True, all(normalized(found.get(key)) == normalized(value) for key, value in case['arguments'].items())


async def predict(model, tools, case):
    context = ChatContext()
    context.add_message(role='system', content='You are Orbit, a voice assistant. Use tools for the requested data or action. '
                        'The workspace timezone is Asia/Kolkata. Use explicit IDs supplied by the owner. '
                        + GOOGLE_INSTRUCTIONS + GITHUB_INSTRUCTIONS + CONNECTION_INSTRUCTIONS)
    context.add_message(role='user', content=case['utterance'])
    candidates = [tool for tool in tools if allowed(tool.id, case['utterance'])]
    async with model.chat(chat_ctx=context, tools=candidates) as response:
        async for chunk in response:
            if chunk.delta and chunk.delta.tool_calls:
                return chunk.delta.tool_calls[0]
    return None


async def run(args):
    load_dotenv(BACKEND_DIR / '.env')
    cases = [json.loads(line) for line in FIXTURE.read_text().splitlines()]
    fixtures = GoogleSettings(Path('fixture-oauth.json'), Path('fixture-token.json'), 'primary', '@default', 'Asia/Kolkata', '')
    tools = (find_function_tools(GoogleVoiceTools(fixtures)) + github_tools_for_browser()
             + find_function_tools(ConnectionVoiceTools()))
    validate_cases(cases, tools)
    if args.validate:
        print(f'{len(cases)} synthetic cases validated against registered tool names and the voice authorization guard.')
        return
    previous = {}
    if args.retry_report:
        report = json.loads(args.retry_report.read_text())
        previous = {row['id']: row for row in report['cases']}
        cases = [case for case in cases if 'tool_correct' not in previous.get(case['id'], {})]
    cases = cases[args.offset:args.offset + args.limit]
    model = create_voice_llm()
    rows = []
    consecutive_errors = 0
    try:
        for case in cases:
            try:
                async with asyncio.timeout(args.case_timeout):
                    call = await predict(model, tools, case)
                name_ok, args_ok = score(case, call)
                result = {'id': case['id'], 'expected': case['tool'], 'predicted': call.name if call else None,
                          'tool_correct': name_ok, 'arguments_correct': args_ok}
                consecutive_errors = 0
            except Exception as error:
                result = {'id': case['id'], 'expected': case['tool'], 'error': type(error).__name__}
                consecutive_errors += 1
            rows.append(result)
            print(f"Case {case['id']}: {result.get('error') or ('pass' if result['arguments_correct'] else 'miss')}",
                  file=sys.stderr, flush=True)
            if consecutive_errors >= args.stop_after_errors:
                break
            await asyncio.sleep(args.interval)
    finally:
        await model.aclose()
    attempted_this_run = len(rows)
    rows = [row for _, row in sorted({**previous, **{row['id']: row for row in rows}}.items())]
    scored = [row for row in rows if 'error' not in row]
    report = {'requested_this_run': len(cases), 'attempted_this_run': attempted_this_run,
              'attempted': len(rows), 'scored': len(scored), 'errors': len(rows) - len(scored),
              'tool_correct': sum(row['tool_correct'] for row in scored),
              'tool_and_arguments_correct': sum(row['arguments_correct'] for row in scored), 'cases': rows}
    if scored:
        report['tool_accuracy'] = round(report['tool_correct'] / len(scored), 3)
        report['tool_and_arguments_accuracy'] = round(report['tool_and_arguments_correct'] / len(scored), 3)
    print(json.dumps(report, indent=2))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--validate', action='store_true', help='Validate the fixture and guards locally, without model requests.')
    parser.add_argument('--limit', type=int, default=50)
    parser.add_argument('--offset', type=int, default=0)
    parser.add_argument('--interval', type=float, default=1.5)
    parser.add_argument('--case-timeout', type=float, default=12)
    parser.add_argument('--stop-after-errors', type=int, default=5)
    parser.add_argument('--retry-report', type=Path, help='Retry cases without a scored response and retain the other results.')
    asyncio.run(run(parser.parse_args()))
