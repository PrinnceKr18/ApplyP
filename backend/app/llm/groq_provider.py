"""Groq provider (OpenAI-compatible chat completions API) — used when Anthropic is unavailable."""

import asyncio
import json
from typing import Any

import httpx
from pydantic import BaseModel, ValidationError

from app.llm.base import (
    LLMOutputError,
    LLMRefusalError,
    LLMResult,
    LLMTransientError,
    LLMUnavailableError,
    strict_json_schema,
)

GROQ_CHAT_URL = "https://api.groq.com/openai/v1/chat/completions"
_RETRY_STATUSES = {429, 500, 502, 503, 504}
_MAX_ATTEMPTS = 3


class GroqProvider:
    name = "groq"

    def __init__(
        self,
        *,
        api_key: str,
        model: str,
        reasoning_effort: str = "medium",
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.model = model
        self._api_key = api_key
        self._reasoning_effort = reasoning_effort
        self._transport = transport

    async def generate_structured[T: BaseModel](
        self, *, system: str, user: str, schema: type[T], max_tokens: int
    ) -> LLMResult[T]:
        body: dict[str, Any] = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "response_format": {
                "type": "json_schema",
                "json_schema": {
                    "name": schema.__name__,
                    "strict": True,
                    "schema": strict_json_schema(schema),
                },
            },
            "max_completion_tokens": max_tokens,
            "reasoning_effort": self._reasoning_effort,
        }
        headers = {"Authorization": f"Bearer {self._api_key}"}
        async with httpx.AsyncClient(timeout=120.0, transport=self._transport) as client:
            data = await self._post_with_retry(client, body, headers)

        try:
            choice = data["choices"][0]
            finish = choice.get("finish_reason")
            content = choice["message"].get("content")
        except (KeyError, IndexError, TypeError) as exc:
            raise LLMOutputError("Unexpected Groq response shape") from exc
        if finish == "length":
            raise LLMOutputError("Output was cut off at max_tokens")
        if finish == "content_filter" or choice["message"].get("refusal"):
            raise LLMRefusalError("Groq model declined the request")
        if not content:
            raise LLMOutputError("Response contained no content")
        try:
            value = schema.model_validate_json(content)
        except ValidationError as exc:
            raise LLMOutputError(f"Output did not match {schema.__name__}") from exc
        usage = data.get("usage") or {}
        return LLMResult(
            value=value,
            provider=self.name,
            model=str(data.get("model", self.model)),
            input_tokens=usage.get("prompt_tokens"),
            output_tokens=usage.get("completion_tokens"),
        )

    async def _post_with_retry(
        self, client: httpx.AsyncClient, body: dict[str, Any], headers: dict[str, str]
    ) -> dict[str, Any]:
        for attempt in range(1, _MAX_ATTEMPTS + 1):
            try:
                r = await client.post(GROQ_CHAT_URL, json=body, headers=headers)
            except httpx.TransportError as exc:
                if attempt == _MAX_ATTEMPTS:
                    raise LLMTransientError(
                        f"Groq connection failed: {type(exc).__name__}"
                    ) from exc
                await asyncio.sleep(2**attempt)
                continue
            if r.status_code in (401, 403):
                raise LLMUnavailableError(f"Groq credentials rejected (HTTP {r.status_code})")
            if r.status_code == 404:
                raise LLMUnavailableError(f"Groq model not available: {self.model}")
            if r.status_code in _RETRY_STATUSES:
                if attempt == _MAX_ATTEMPTS:
                    raise LLMTransientError(f"Groq returned HTTP {r.status_code}")
                retry_after = r.headers.get("retry-after")
                delay = float(retry_after) if retry_after and retry_after.isdigit() else 2**attempt
                await asyncio.sleep(min(delay, 30))
                continue
            if r.status_code >= 400:
                # Groq reports schema-validation failures of the output as 400 json_validate_failed.
                raise LLMOutputError(f"Groq rejected the request (HTTP {r.status_code})")
            try:
                parsed: dict[str, Any] = r.json()
            except json.JSONDecodeError as exc:
                raise LLMOutputError("Groq returned invalid JSON") from exc
            return parsed
        raise LLMTransientError("Groq retries exhausted")  # pragma: no cover
