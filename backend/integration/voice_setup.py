"""Inspect voice routing and missing key names without paid requests."""

import json

from dotenv import load_dotenv
from config import BACKEND_DIR


def main():
    load_dotenv(BACKEND_DIR / '.env')
    from voice.providers import provider_status
    from voice.budget import HistoryBudget
    from voice.speech import SpeechSettings
    status = provider_status()
    history, speech = HistoryBudget.from_env(), SpeechSettings.from_env()
    print(json.dumps({**status, 'history_items': history.max_items, 'history_chars': history.max_chars,
                      'restored_messages': history.restore_messages, 'preemptive_generation': speech.preemptive,
                      'paid_stt_keyterms': speech.use_keyterms,
                      'foreground_filter': False, 'noise_cancellation': False,
                      'paid_voice_isolation': False,
                      'key_validity_tested': False, 'runtime_call_tested': False}, indent=2))


if __name__ == '__main__':
    main()
