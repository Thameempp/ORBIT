"""Speech recognition and turn timing profiles for Orbit voice conversations."""

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import dotenv_values

from config import BACKEND_DIR
from livekit.agents import TurnHandlingOptions
from livekit.plugins import elevenlabs, deepgram, silero
from voice.budget import flag
from voice.providers import direct_providers, require_key


def refresh_speech_credentials(env_file: Path = BACKEND_DIR / '.env') -> bool:
    """Read rotated local STT keys at job start, instead of reusing a parent's key.

    Spawned idle processes inherit the worker's original environment. Reading
    only the ElevenLabs keys here keeps other configuration unchanged and also
    supports switching between its two accepted environment variable names.
    Deployments with environment-only secrets retain their existing values.
    """
    names = ('ELEVEN_API_KEY', 'ELEVENLABS_API_KEY')
    values = dotenv_values(env_file)
    if not any(name in values for name in names):
        return False
    for name in names:
        os.environ.pop(name, None)
    for name in names:
        value = values.get(name)
        if value and value.strip():
            os.environ[name] = value.strip()
    return True


@dataclass(frozen=True)
class SpeechSettings:
    model: str = "elevenlabs/scribe_v2_realtime"
    language: str = "en"
    keyterms: tuple[str, ...] = ("Orbit", "Gmail", "Google Tasks", "Google Calendar", "snooze", "reminder")
    min_delay: float = 0.0
    max_delay: float = 1.2
    eot_timeout_ms: int = 1000
    pickup_pause: float = 0.3
    background_volume: float = 0.0
    vad_threshold: float = 0.6
    min_speech: float = 0.18
    min_silence: float = 0.4
    preemptive: bool = False
    use_keyterms: bool = False
    profile: str = 'balanced'

    @property
    def uses_flux(self):
        return self.model.startswith("deepgram/flux")

    @property
    def uses_elevenlabs(self):
        return self.model == "elevenlabs/scribe_v2_realtime"

    @property
    def native_turn_detection(self):
        return self.uses_flux or self.uses_elevenlabs

    @classmethod
    def from_env(cls):
        def number(key, default, lower, upper):
            try:
                value = float(os.getenv(key) or default)
            except ValueError:
                raise ValueError(f"{key} must be numeric.") from None
            if not lower <= value <= upper:
                raise ValueError(f"{key} must be between {lower} and {upper}.")
            return value
        model = os.getenv("LIVEKIT_STT_MODEL", "").strip() or cls.model
        if model.startswith("elevenlabs/") and model != "elevenlabs/scribe_v2_realtime":
            raise ValueError("Use elevenlabs/scribe_v2_realtime for streaming voice transcription.")
        language = os.getenv("LIVEKIT_STT_LANGUAGE", "").strip() or "en"
        if model.endswith("flux-general-en") and language != "en":
            raise ValueError("flux-general-en requires English. Choose a supported multilingual STT model for another language.")
        profile = os.getenv('ORBIT_TURN_PROFILE', 'balanced').strip().lower()
        if profile not in {'balanced', 'fast', 'semantic'}:
            raise ValueError('ORBIT_TURN_PROFILE must be balanced, fast or semantic.')
        native = model.startswith(("deepgram/flux", "elevenlabs/"))
        minimum = number("LIVEKIT_ENDPOINT_MIN_DELAY", .15 if profile == 'semantic' else 0 if native else .25, 0, 3)
        maximum = number("LIVEKIT_ENDPOINT_MAX_DELAY", {'balanced': 1.2, 'fast': .75, 'semantic': 1.7}[profile], minimum, 10)
        timeout = number("LIVEKIT_STT_EOT_TIMEOUT_MS", 1000, 500, 10000)
        if not timeout.is_integer():
            raise ValueError("LIVEKIT_STT_EOT_TIMEOUT_MS must be an integer.")
        terms = tuple(dict.fromkeys(term.strip() for term in os.getenv("LIVEKIT_STT_KEYTERMS", ",".join(cls.keyterms)).split(",") if term.strip()))
        if len(terms) > 50 or sum(map(len, terms)) > 1000:
            raise ValueError("Use at most 50 STT keyterms totaling 1000 characters.")
        if model.startswith("elevenlabs/") and any(len(term) > 20 for term in terms):
            raise ValueError("ElevenLabs realtime STT keyterms must be at most 20 characters each.")
        return cls(model, language, terms, minimum, maximum, int(timeout),
                   number("LIVEKIT_PICKUP_PAUSE_SECONDS", 0.3, 0, 2),
                   number("LIVEKIT_BACKGROUND_AUDIO_VOLUME", 0, 0, 1),
                   number('ORBIT_VAD_THRESHOLD', 0.6, 0.1, 0.95),
                   number('ORBIT_VAD_MIN_SPEECH_SECONDS', 0.18, 0.05, 0.5),
                   number('ORBIT_VAD_MIN_SILENCE_SECONDS', .32 if profile == 'fast' else .4, 0.25, 2),
                   flag('ORBIT_PREEMPTIVE_GENERATION', profile != 'balanced'), flag('ORBIT_STT_USE_KEYTERMS'), profile)

    def create_stt(self):
        direct_providers()
        if self.uses_elevenlabs:
            key = os.getenv("ELEVEN_API_KEY", "").strip() or os.getenv("ELEVENLABS_API_KEY", "").strip()
            if not key:
                raise ValueError("Set ELEVEN_API_KEY in backend/.env for ElevenLabs speech recognition.")
            return elevenlabs.STT(
                api_key=key, model="scribe_v2_realtime", language_code=self.language,
                sample_rate=16000, audio_chunk_duration_ms=50,
                server_vad={"vad_silence_threshold_secs": self.min_silence,
                            "vad_threshold": self.vad_threshold,
                            "min_speech_duration_ms": round(self.min_speech * 1000), "min_silence_duration_ms": 150},
                **({'keyterms': list(self.keyterms)} if self.use_keyterms else {}),
            )
        if not self.model.startswith('deepgram/'):
            raise ValueError('Direct STT routing supports ElevenLabs or Deepgram. Choose a supported LIVEKIT_STT_MODEL.')
        key = require_key('DEEPGRAM_API_KEY')
        if self.uses_flux:
            return deepgram.STTv2(api_key=key, model=self.model.removeprefix('deepgram/'),
                                   eot_threshold=0.7, eot_timeout_ms=self.eot_timeout_ms,
                                   **({'keyterms': list(self.keyterms)} if self.use_keyterms else {}))
        return deepgram.STT(api_key=key, model=self.model.removeprefix('deepgram/'),
                            language=self.language, smart_format=True, punctuate=True, no_delay=True,
                            **({'keyterms': list(self.keyterms)} if self.use_keyterms else {}))

    def turn_handling(self):
        detection = 'stt' if self.native_turn_detection else 'vad'
        if self.profile == 'semantic':
            from livekit.plugins.turn_detector.multilingual import MultilingualModel

            detection = MultilingualModel()
        return TurnHandlingOptions(
            turn_detection=detection,
            endpointing={"min_delay": self.min_delay, "max_delay": self.max_delay},
            # Explicit VAD mode prevents Cloud/dev defaults from enabling the
            # remote adaptive interruption model. Silero runs locally on CPU.
            interruption={'enabled': True, 'mode': 'vad', 'min_duration': 0.25,
                          'min_words': 0, 'resume_false_interruption': True, 'false_interruption_timeout': 1.5},
            preemptive_generation={"enabled": self.preemptive, "preemptive_tts": False},
        )

    def create_vad(self):
        return silero.VAD.load(activation_threshold=self.vad_threshold, min_speech_duration=self.min_speech,
                               min_silence_duration=self.min_silence, prefix_padding_duration=0.3,
                               sample_rate=16000, force_cpu=True)

    def stt_context(self):
        # Optional keyword biasing is passed straight to the provider plugin.
        return {}
