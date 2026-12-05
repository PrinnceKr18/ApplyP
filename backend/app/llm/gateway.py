"""Chooses and fails over between LLM providers.

Order: Anthropic (default), then Groq. A provider is skipped when it is not configured, and the
next one is tried only when a provider is *unavailable* (missing or rejected credentials, model
not found). Refusals, bad output and transient errors are returned to the caller unchanged:
switching providers would hide them.
"""

import os

from pydantic import BaseModel

from app.core.config import Settings, get_settings
from app.core.logging import get_logger
from app.llm.anthropic_provider import AnthropicProvider
from app.llm.base import LLMProvider, LLMResult, LLMUnavailableError
from app.llm.groq_provider import GroqProvider

log = get_logger(__name__)


class LLMGateway:
    def __init__(self, providers: list[LLMProvider]) -> None:
        self.providers = providers

    async def generate_structured[T: BaseModel](
        self, *, system: str, user: str, schema: type[T], max_tokens: int = 16000
    ) -> LLMResult[T]:
        if not self.providers:
            raise LLMUnavailableError(
                "No LLM provider configured: set ANTHROPIC_API_KEY or GROQ_API_KEY"
            )
        reasons: list[str] = []
        for provider in self.providers:
            try:
                result = await provider.generate_structured(
                    system=system, user=user, schema=schema, max_tokens=max_tokens
                )
            except LLMUnavailableError as exc:
                log.warning("llm.provider_unavailable", provider=provider.name, reason=str(exc))
                reasons.append(f"{provider.name}: {exc}")
                continue
            log.info(
                "llm.call",
                provider=result.provider,
                model=result.model,
                schema=schema.__name__,
                input_tokens=result.input_tokens,
                output_tokens=result.output_tokens,
            )
            return result
        raise LLMUnavailableError("All LLM providers unavailable: " + "; ".join(reasons))


def _anthropic_configured(settings: Settings) -> bool:
    return settings.anthropic_api_key is not None or bool(os.environ.get("ANTHROPIC_AUTH_TOKEN"))


def build_gateway(settings: Settings | None = None) -> LLMGateway:
    settings = settings or get_settings()
    providers: list[LLMProvider] = []
    if _anthropic_configured(settings):
        key = settings.anthropic_api_key
        if key is not None:
            import anthropic

            client = anthropic.AsyncAnthropic(
                api_key=key.get_secret_value(), timeout=120.0, max_retries=2
            )
            providers.append(AnthropicProvider(model=settings.llm_model, client=client))
        else:
            providers.append(AnthropicProvider(model=settings.llm_model))
    if settings.groq_api_key is not None:
        providers.append(
            GroqProvider(
                api_key=settings.groq_api_key.get_secret_value(), model=settings.groq_model
            )
        )
    return LLMGateway(providers)
