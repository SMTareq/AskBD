"""Chat completions with tool calling over several free providers, with fallback.

Groq, Gemini and OpenRouter all speak the OpenAI chat-completions protocol, so one small
httpx client covers them. Providers are tried in order. A provider is skipped when it has no
API key, and the next one is used when it answers 429/5xx/4xx, cannot be reached, or sends an
empty reply.
"""

import json
import logging
from dataclasses import dataclass

import httpx

from app.ai.types import AssistantMessage, LLMError, LLMNotConfigured, ToolCall
from app.core.config import Settings, get_settings

logger = logging.getLogger(__name__)

# Default model IDs change over time. Override with GROQ_MODEL / GEMINI_MODEL / OPENROUTER_MODEL.
PROVIDER_DEFAULTS: dict[str, tuple[str, str]] = {
    "groq": ("https://api.groq.com/openai/v1", "openai/gpt-oss-20b"),
    "gemini": ("https://generativelanguage.googleapis.com/v1beta/openai", "gemini-3.5-flash"),
    "openrouter": ("https://openrouter.ai/api/v1", "google/gemma-4-31b-it:free"),
}


@dataclass(frozen=True)
class Provider:
    name: str
    base_url: str
    api_key: str
    model: str


def configured_providers(settings: Settings | None = None) -> list[Provider]:
    s = settings or get_settings()
    providers: list[Provider] = []
    for name in (p.strip().lower() for p in s.llm_providers.split(",")):
        if name not in PROVIDER_DEFAULTS:
            continue
        key = getattr(s, f"{name}_api_key")
        if not key:
            continue
        base_url, default_model = PROVIDER_DEFAULTS[name]
        model = getattr(s, f"{name}_model") or default_model
        providers.append(Provider(name, base_url, key, model))
    return providers


def _make_client() -> httpx.Client:
    # Separated so tests can swap in httpx.MockTransport.
    return httpx.Client(timeout=httpx.Timeout(60.0, connect=10.0))


def parse_message(message: dict, provider_name: str) -> AssistantMessage:
    calls: list[ToolCall] = []
    for i, raw in enumerate(message.get("tool_calls") or []):
        fn = raw.get("function") or {}
        raw_args = fn.get("arguments") or "{}"
        try:
            args = json.loads(raw_args) if isinstance(raw_args, str) else dict(raw_args)
            if not isinstance(args, dict):
                args = None
        except (ValueError, TypeError):
            args = None
        calls.append(
            ToolCall(
                id=raw.get("id") or f"call_{i}",
                name=fn.get("name") or "",
                arguments=args,
                arguments_raw=raw_args if isinstance(raw_args, str) else json.dumps(raw_args),
                extra=raw.get("extra_content"),
            )
        )
    return AssistantMessage(content=(message.get("content") or "").strip(), tool_calls=calls, provider=provider_name)


def chat_with_tools(messages: list[dict], tools: list[dict], max_tokens: int = 1200) -> AssistantMessage:
    providers = configured_providers()
    if not providers:
        raise LLMNotConfigured("No LLM provider is configured. Add an API key to .env.")

    for provider in providers:
        payload: dict = {
            "model": provider.model,
            "messages": messages,
            "tools": tools,
            "tool_choice": "auto",
            "temperature": 0,
            "max_tokens": max_tokens,
        }
        if provider.name == "groq" and "gpt-oss" in provider.model:
            # Reasoning models spend tokens thinking first. Keep that short so the visible
            # reply is not cut off by max_tokens.
            payload["reasoning_effort"] = "low"
            payload["max_tokens"] = max_tokens + 1500

        client = _make_client()
        try:
            response = client.post(
                f"{provider.base_url}/chat/completions",
                headers={"Authorization": f"Bearer {provider.api_key}"},
                json=payload,
            )
        except httpx.HTTPError:
            logger.warning("llm provider %s unreachable", provider.name)
            client.close()
            continue
        client.close()
        if response.status_code == 429 or response.status_code >= 500:
            logger.warning("llm provider %s unavailable (HTTP %s), trying next", provider.name, response.status_code)
            continue
        if response.status_code >= 400:
            # Bad key, bad model ID, a model that does not support tools: try the next provider.
            logger.error(
                "llm provider %s rejected request (HTTP %s): %s",
                provider.name,
                response.status_code,
                response.text[:300],
            )
            continue
        try:
            message = response.json()["choices"][0]["message"]
        except (ValueError, KeyError, IndexError, TypeError):
            logger.error("llm provider %s sent an unreadable reply", provider.name)
            continue

        reply = parse_message(message, provider.name)
        if not reply.content and not reply.tool_calls:
            logger.warning("llm provider %s sent an empty reply, trying next", provider.name)
            continue
        return reply

    raise LLMError("All model providers are unavailable right now. Try again in a minute.")
