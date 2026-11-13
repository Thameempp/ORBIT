"""Direct Google API requests, never LiveKit-hosted LLM inference.

The livekit.plugins.google module is a local SDK connector to Google's API;
its name in logs does not mean requests are billed through LiveKit Inference.
"""

import asyncio
import logging
from dataclasses import replace

from google.genai import types
from livekit.agents import APIConnectOptions, SessionConnectOptions, llm
from livekit.agents.llm.fallback_adapter import FallbackLLMStream
from livekit.plugins import google
from voice.providers import direct_providers, require_key, llm_configuration, llm_fallback_models, google_endpoint
from voice.budget import number


class DirectGeminiStream(FallbackLLMStream):
    def _try_recovery(self, provider):
        # The SDK's stream (not the adapter) starts unused recovery completions.
        # A new voice session will retry the primary without background probes.
        pass

    async def _try_generate(self, *, llm, check_recovery=False):
        source = super()._try_generate(llm=llm, check_recovery=check_recovery)
        deadline = asyncio.get_running_loop().time() + self._fallback_adapter.first_response_timeout
        emitted = False
        try:
            while True:
                if emitted:
                    chunk = await anext(source)
                else:
                    # Google's HTTP deadline must be >=10s. Bound the wait for
                    # first usable output locally without cutting a healthy reply
                    # off five seconds after it starts streaming.
                    async with asyncio.timeout_at(deadline):
                        chunk = await anext(source)
                emitted = emitted or chunk.has_response()
                yield chunk
        except StopAsyncIteration:
            return
        finally:
            await source.aclose()


class DirectGeminiFallback(llm.FallbackAdapter):
    """SDK failover with no billable background recovery probes or replay.

    A working fallback stays selected for the session. A fresh session tries the
    primary again. Neither layer retries a partially emitted response/tool call.
    """
    def __init__(self, providers, *, attempt_timeout=5):
        self.providers = tuple(providers)
        self.first_response_timeout = attempt_timeout
        super().__init__(list(providers), attempt_timeout=max(10, attempt_timeout),
                         max_retry_per_llm=0, retry_on_chunk_sent=False, sticky=True)

    def chat(self, *, chat_ctx, tools=None, conn_options=None, **kwargs):
        # The Google plugin caches thought signatures per model instance. A
        # fallback has not generated historical tool calls, so use Google's
        # documented imported-history marker for completed calls it cannot sign.
        # Preserve real signatures already held by the provider; never alter or
        # re-execute the completed calls/results themselves.
        context = chat_ctx
        completed = {item.call_id for item in context.items if item.type == 'function_call_output'}
        for provider in self.providers:
            signatures = getattr(provider, '_thought_signatures', None)
            if signatures is not None:
                for item in context.items:
                    if item.type == 'function_call' and item.call_id in completed:
                        signatures.setdefault(item.call_id, b'skip_thought_signature_validator')
        options = conn_options or APIConnectOptions()
        return DirectGeminiStream(self, chat_ctx=chat_ctx, tools=tools or [],
                                  conn_options=replace(options, max_retry=0), **kwargs)

    async def aclose(self):
        await super().aclose()
        await asyncio.gather(*(provider.aclose() for provider in self.providers))


def voice_connection_options():
    # The adapter already tries each model once. Prevent another session-level
    # retry loop from replaying the entire failed chain after its last error.
    return SessionConnectOptions(llm_conn_options=APIConnectOptions(max_retry=0))


def create_voice_llm():
    max_tokens = number('ORBIT_LLM_MAX_OUTPUT_TOKENS', 1024, 256, 8192, integer=True)
    direct_providers()
    _, model, keys = llm_configuration()
    api_key = require_key(*keys)
    models = [model, *llm_fallback_models(model)]
    timeout = number('ORBIT_LLM_ATTEMPT_TIMEOUT_SECONDS', 5, 2, 20)
    logging.getLogger('orbit.voice.llm').info(
        'LLM routing=direct endpoint=%s provider=google primary=%s fallbacks=%s managed_inference=disabled',
        google_endpoint(), model, ','.join(models[1:]) or 'none')
    providers = [google.LLM(
        api_key=api_key, vertexai=False, model=name, max_output_tokens=max_tokens,
        thinking_config={'thinking_budget': 0} if name.startswith('gemini-2.5-') else {'thinking_level': 'minimal'},
        http_options=types.HttpOptions(base_url=google_endpoint(), api_version='v1beta',
                                       retry_options=types.HttpRetryOptions(attempts=1)),
    ) for name in models]
    if len(providers) == 1:
        return providers[0]
    adapter = DirectGeminiFallback(providers, attempt_timeout=timeout)
    @adapter.on('llm_availability_changed')
    def availability(event):
        if not event.available:
            logging.getLogger('orbit.voice.llm').warning(
                'Direct Google model unavailable model=%s; using remaining configured models if available', event.llm.model)
    return adapter
