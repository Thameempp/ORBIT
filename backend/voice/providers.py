"""Direct AI provider routing. LiveKit is used only for audio transport and SIP."""

import os
import re
import logging
from pathlib import Path

from dotenv import dotenv_values
from config import BACKEND_DIR

from livekit.plugins import cartesia, elevenlabs
from voice.streaming import StreamingPhraseTokenizer

DEFAULT_LLM_MODEL = 'google/gemini-3.5-flash-lite'
GOOGLE_LLM_ENDPOINT = 'https://generativelanguage.googleapis.com'


def refresh_tts_credentials(env_file: Path = BACKEND_DIR / '.env'):
    """Apply a rotated Cartesia key on new jobs; never switch providers."""
    values = dotenv_values(env_file)
    if 'CARTESIA_API_KEY' in values:
        os.environ.pop('CARTESIA_API_KEY', None)
        if value := (values.get('CARTESIA_API_KEY') or '').strip():
            os.environ['CARTESIA_API_KEY'] = value


def refresh_google_credentials(env_file: Path = BACKEND_DIR / '.env'):
    """Use the owner's current Google key when a new worker job starts."""
    names = ('GOOGLE_API_KEY', 'GEMINI_API_KEY')
    values = dotenv_values(env_file)
    if any(name in values for name in names):
        for name in names:
            os.environ.pop(name, None)
        for name in names:
            if value := (values.get(name) or '').strip():
                os.environ[name] = value


def google_endpoint():
    override = os.getenv('GOOGLE_GEMINI_BASE_URL', '').strip().rstrip('/')
    if override and override != GOOGLE_LLM_ENDPOINT:
        raise ValueError('Orbit LLM requests must go directly to ' + GOOGLE_LLM_ENDPOINT + '. Remove GOOGLE_GEMINI_BASE_URL overrides.')
    return GOOGLE_LLM_ENDPOINT


def llm_configuration():
    """Resolve the direct provider from the model ID, shared by checks and worker."""
    model = os.getenv('LIVEKIT_LLM_MODEL', '').strip() or DEFAULT_LLM_MODEL
    google_endpoint()
    if re.fullmatch(r'(?:google/)?gemini-[a-z0-9][a-z0-9.-]*', model):
        return 'google', model.removeprefix('google/'), ('GOOGLE_API_KEY', 'GEMINI_API_KEY')
    raise ValueError('LIVEKIT_LLM_MODEL must be a direct Google Gemini model ID.')


def llm_fallback_models(primary):
    configured = os.getenv('ORBIT_LLM_FALLBACK_MODELS', 'google/gemini-3.1-flash-lite')
    models = []
    for value in configured.split(','):
        value = value.strip().removeprefix('google/')
        if not value:
            continue
        if not re.fullmatch(r'gemini-[a-z0-9][a-z0-9.-]*', value):
            raise ValueError('ORBIT_LLM_FALLBACK_MODELS must contain direct Gemini model IDs only.')
        if value != primary and value not in models:
            models.append(value)
    if len(models) > 2:
        raise ValueError('Configure at most two Gemini fallback models.')
    return models


def direct_providers():
    mode = os.getenv('ORBIT_AI_ROUTING', 'direct').strip().lower()
    if mode != 'direct':
        raise ValueError('Orbit requires direct AI billing. Set ORBIT_AI_ROUTING=direct in backend/.env.')
    return True


def require_key(*names):
    for name in names:
        value = os.getenv(name, '').strip()
        if value:
            return value
    raise ValueError(f"Set {names[0]} in backend/.env for direct provider billing.")


def tts_provider():
    provider = os.getenv('ORBIT_TTS_PROVIDER', 'cartesia').strip().lower()
    if provider not in {'cartesia', 'elevenlabs'}:
        raise ValueError('ORBIT_TTS_PROVIDER must be cartesia or elevenlabs.')
    return provider


def create_voice_tts():
    direct_providers()
    provider = tts_provider()
    if provider == 'elevenlabs':
        return elevenlabs.TTS(api_key=require_key('ELEVEN_API_KEY', 'ELEVENLABS_API_KEY'),
                              model=os.getenv('ELEVEN_TTS_MODEL') or 'eleven_flash_v2_5',
                              voice_id=os.getenv('ELEVEN_TTS_VOICE_ID') or 'hpp4J3VqNfWAUOO0d1Us')
    model = os.getenv('CARTESIA_TTS_MODEL') or 'sonic-3.5'
    voice = os.getenv('CARTESIA_VOICE_ID') or 'a167e0f3-df7e-4d52-a9c3-f949145efdab'
    tokenizer = StreamingPhraseTokenizer.from_env()
    logging.getLogger('orbit.voice').info(
        'TTS routing=direct provider=cartesia streaming=phrases first_chars=%d chunk_chars=%d max_delay_ms=%d',
        tokenizer.first_chars, tokenizer.chunk_chars, round(tokenizer.max_delay * 1000))
    return cartesia.TTS(api_key=require_key('CARTESIA_API_KEY'), model=model,
                        voice=voice, language='en', sample_rate=24000,
                        tokenizer=tokenizer, text_pacing=False)


def provider_status():
    """Configuration only, with no API requests, keys or claims of key validity."""
    direct_providers()
    provider = tts_provider()
    llm_provider, llm_model, llm_keys = llm_configuration()
    fallbacks = llm_fallback_models(llm_model)
    missing = []
    if not any(os.getenv(name, '').strip() for name in llm_keys):
        missing.append(llm_keys[0])
    if provider == 'cartesia' and not os.getenv('CARTESIA_API_KEY', '').strip():
        missing.append('CARTESIA_API_KEY')
    model = os.getenv('LIVEKIT_STT_MODEL') or 'elevenlabs/scribe_v2_realtime'
    eleven = model.startswith('elevenlabs/') or provider == 'elevenlabs'
    if eleven and not any(os.getenv(name, '').strip() for name in ('ELEVEN_API_KEY', 'ELEVENLABS_API_KEY')):
        missing.append('ELEVEN_API_KEY')
    if model.startswith('deepgram/') and not os.getenv('DEEPGRAM_API_KEY', '').strip():
        missing.append('DEEPGRAM_API_KEY')
    return {'routing': 'direct', 'llm_endpoint': google_endpoint(), 'managed_llm_inference': False, 'cloud_session_recording': False, 'tts_provider': provider,
            'llm_provider': llm_provider, 'llm_model': llm_model,
            'llm_fallback_models': fallbacks,
            'vad': 'local/silero', 'configured': not missing, 'missing_keys': missing}
