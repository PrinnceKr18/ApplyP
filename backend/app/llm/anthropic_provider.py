"""Anthropic (Claude) provider — the default."""

from typing import Literal

import anthropic
from anthropic.types.beta import BetaMessageParam, BetaOutputConfigParam
from pydantic import BaseModel, ValidationError

from app.llm.base import (
    LLMOutputError,
    LLMRefusalError,
    LLMResult,
    LLMTransientError,
    LLMUnavailableError,
    strict_json_schema,
)

# Server-side refusal fallback: if Claude declines, the API re-runs the request on
# Anthropic's recommended fallback model inside the same call.
_FALLBACK_BETA = "server-side-fallback-2026-07-01"


class AnthropicProvider:
    name = "anthropic"

    def __init__(
        self,
        *,
        model: str,
        effort: Literal["low", "medium", "high", "xhigh", "max"] = "medium",
        client: anthropic.AsyncAnthropic | None = None,
    ) -> None:
        self.model = model
        self._effort = effort
        # Credentials resolve from ANTHROPIC_API_KEY (or other standard SDK sources).
        self._client = client or anthropic.AsyncAnthropic(timeout=120.0, max_retries=2)

    async def generate_structured[T: BaseModel](
        self, *, system: str, user: str, schema: type[T], max_tokens: int
    ) -> LLMResult[T]:
        messages: list[BetaMessageParam] = [{"role": "user", "content": user}]
        output_config: BetaOutputConfigParam = {
            "effort": self._effort,
            "format": {"type": "json_schema", "schema": strict_json_schema(schema)},
        }
        try:
            response = await self._client.beta.messages.create(
                model=self.model,
                max_tokens=max_tokens,
                system=system,
                messages=messages,
                output_config=output_config,
                betas=[_FALLBACK_BETA],
                fallbacks="default",
            )
        except (
            anthropic.AuthenticationError,
            anthropic.PermissionDeniedError,
            anthropic.CredentialsError,
        ) as exc:
            raise LLMUnavailableError(
                f"Anthropic credentials rejected: {type(exc).__name__}"
            ) from exc
        except anthropic.NotFoundError as exc:
            raise LLMUnavailableError(f"Anthropic model not available: {self.model}") from exc
        except anthropic.BadRequestError as exc:
            raise LLMOutputError(f"Anthropic rejected the request: {exc.message}") from exc
        except (
            anthropic.RateLimitError,
            anthropic.APIConnectionError,
            anthropic.InternalServerError,
            anthropic.APIStatusError,
        ) as exc:
            raise LLMTransientError(f"Anthropic call failed: {type(exc).__name__}") from exc

        if response.stop_reason == "refusal":
            category = response.stop_details.category if response.stop_details else None
            raise LLMRefusalError(f"Claude declined the request (category: {category})")
        if response.stop_reason == "max_tokens":
            raise LLMOutputError("Output was cut off at max_tokens")
        text = next((b.text for b in response.content if b.type == "text"), None)
        if text is None:
            raise LLMOutputError("Response contained no text block")
        try:
            value = schema.model_validate_json(text)
        except ValidationError as exc:
            raise LLMOutputError(f"Output did not match {schema.__name__}") from exc
        return LLMResult(
            value=value,
            provider=self.name,
            model=response.model,
            input_tokens=response.usage.input_tokens,
            output_tokens=response.usage.output_tokens,
        )
