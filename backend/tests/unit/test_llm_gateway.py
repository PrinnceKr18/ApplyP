"""LLM gateway and providers, with HTTP mocked at the transport (the real SDK/client code runs)."""

import json
from typing import Any

import anthropic
import httpx
import httpx2
import pytest
from pydantic import BaseModel

from app.core.config import Settings
from app.llm.anthropic_provider import AnthropicProvider
from app.llm.base import (
    LLMOutputError,
    LLMRefusalError,
    LLMResult,
    LLMUnavailableError,
    strict_json_schema,
)
from app.llm.gateway import LLMGateway, build_gateway
from app.llm.groq_provider import GroqProvider


class Extract(BaseModel):
    role: str
    skills: list[str]
    years: int | None = None


GOOD = {"role": "AI Engineer", "skills": ["Python"], "years": None}


# ---------- schema ----------


def test_strict_schema_closes_objects_and_requires_every_field() -> None:
    schema = strict_json_schema(Extract)
    assert schema["additionalProperties"] is False
    assert schema["required"] == ["role", "skills", "years"]
    assert "default" not in json.dumps(schema)


# ---------- Anthropic ----------


def _anthropic(handler: Any) -> AnthropicProvider:
    client = anthropic.AsyncAnthropic(
        api_key="test-key",
        max_retries=0,
        http_client=httpx2.AsyncClient(transport=httpx2.MockTransport(handler)),
    )
    return AnthropicProvider(model="claude-opus-5-5", client=client)


def _message(text: str | None, stop_reason: str = "end_turn") -> dict[str, Any]:
    return {
        "id": "msg_test",
        "type": "message",
        "role": "assistant",
        "model": "claude-opus-5-5",
        "content": [] if text is None else [{"type": "text", "text": text}],
        "stop_reason": stop_reason,
        "stop_sequence": None,
        "stop_details": {"type": "refusal", "category": "cyber", "explanation": "x"}
        if stop_reason == "refusal"
        else None,
        "usage": {"input_tokens": 10, "output_tokens": 5},
    }


async def test_anthropic_success_sends_schema_and_fallbacks() -> None:
    seen: dict[str, Any] = {}

    def handler(request: httpx2.Request) -> httpx2.Response:
        seen["body"] = json.loads(request.content)
        seen["beta"] = request.headers.get("anthropic-beta", "")
        return httpx2.Response(200, json=_message(json.dumps(GOOD)))

    result = await _anthropic(handler).generate_structured(
        system="s", user="u", schema=Extract, max_tokens=100
    )
    assert result.value == Extract(**GOOD)
    assert result.provider == "anthropic"
    assert seen["body"]["output_config"]["format"]["type"] == "json_schema"
    assert seen["body"]["fallbacks"] == "default"
    assert "server-side-fallback-2026-07-01" in seen["beta"]
    assert "thinking" not in seen["body"]  # Opus 5.5: never send disabled thinking


async def test_anthropic_refusal_is_reported_not_parsed() -> None:
    provider = _anthropic(lambda r: httpx2.Response(200, json=_message(None, "refusal")))
    with pytest.raises(LLMRefusalError, match="cyber"):
        await provider.generate_structured(system="s", user="u", schema=Extract, max_tokens=100)


async def test_anthropic_truncation_is_an_output_error() -> None:
    provider = _anthropic(
        lambda r: httpx2.Response(200, json=_message('{"role": "A', "max_tokens"))
    )
    with pytest.raises(LLMOutputError, match="cut off"):
        await provider.generate_structured(system="s", user="u", schema=Extract, max_tokens=100)


async def test_anthropic_bad_key_is_unavailable() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(
            401, json={"type": "error", "error": {"type": "authentication_error", "message": "x"}}
        )

    with pytest.raises(LLMUnavailableError):
        await _anthropic(handler).generate_structured(
            system="s", user="u", schema=Extract, max_tokens=100
        )


# ---------- Groq ----------


def _groq(handler: Any) -> GroqProvider:
    return GroqProvider(
        api_key="test-key", model="openai/gpt-oss-20b", transport=httpx.MockTransport(handler)
    )


def _completion(content: str, finish: str = "stop") -> dict[str, Any]:
    return {
        "model": "openai/gpt-oss-20b",
        "choices": [
            {"message": {"role": "assistant", "content": content}, "finish_reason": finish}
        ],
        "usage": {"prompt_tokens": 7, "completion_tokens": 3},
    }


async def test_groq_success_uses_strict_json_schema() -> None:
    seen: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["body"] = json.loads(request.content)
        seen["auth"] = request.headers["authorization"]
        return httpx.Response(200, json=_completion(json.dumps(GOOD)))

    result = await _groq(handler).generate_structured(
        system="s", user="u", schema=Extract, max_tokens=100
    )
    assert result.value == Extract(**GOOD)
    assert result.provider == "groq" and result.output_tokens == 3
    assert seen["body"]["response_format"]["json_schema"]["strict"] is True
    assert seen["auth"] == "Bearer test-key"


@pytest.mark.parametrize(
    ("response", "error"),
    [
        (httpx.Response(401, json={}), LLMUnavailableError),
        (httpx.Response(404, json={}), LLMUnavailableError),
        (httpx.Response(400, json={"error": {"code": "json_validate_failed"}}), LLMOutputError),
        (httpx.Response(200, json=_completion('{"role": "x"', "length")), LLMOutputError),
        (httpx.Response(200, json=_completion('{"role": 5}')), LLMOutputError),
    ],
)
async def test_groq_failures_are_typed(response: httpx.Response, error: type[Exception]) -> None:
    with pytest.raises(error):
        await _groq(lambda r: response).generate_structured(
            system="s", user="u", schema=Extract, max_tokens=100
        )


async def test_groq_retries_rate_limits(monkeypatch: pytest.MonkeyPatch) -> None:
    async def no_sleep(_: float) -> None:
        return None

    monkeypatch.setattr("app.llm.groq_provider.asyncio.sleep", no_sleep)
    responses = iter(
        [
            httpx.Response(429, headers={"retry-after": "1"}),
            httpx.Response(200, json=_completion(json.dumps(GOOD))),
        ]
    )
    result = await _groq(lambda r: next(responses)).generate_structured(
        system="s", user="u", schema=Extract, max_tokens=100
    )
    assert result.value.role == "AI Engineer"


# ---------- gateway ----------


class _Fake:
    def __init__(self, name: str, outcome: Exception | None) -> None:
        self.name, self.model, self.outcome, self.calls = name, "m", outcome, 0

    async def generate_structured(self, **_: Any) -> LLMResult[Extract]:
        self.calls += 1
        if self.outcome:
            raise self.outcome
        return LLMResult(Extract(**GOOD), self.name, "m", 1, 1)


async def test_gateway_fails_over_only_when_unavailable() -> None:
    first, second = _Fake("anthropic", LLMUnavailableError("bad key")), _Fake("groq", None)
    result = await LLMGateway([first, second]).generate_structured(
        system="s", user="u", schema=Extract
    )
    assert result.provider == "groq"


@pytest.mark.parametrize("error", [LLMRefusalError("no"), LLMOutputError("bad")])
async def test_gateway_does_not_hide_refusals_or_bad_output(error: Exception) -> None:
    first, second = _Fake("anthropic", error), _Fake("groq", None)
    with pytest.raises(type(error)):
        await LLMGateway([first, second]).generate_structured(system="s", user="u", schema=Extract)
    assert second.calls == 0


async def test_gateway_with_no_providers_explains_what_to_set() -> None:
    with pytest.raises(LLMUnavailableError, match="ANTHROPIC_API_KEY or GROQ_API_KEY"):
        await LLMGateway([]).generate_structured(system="s", user="u", schema=Extract)


def test_provider_order_follows_configuration(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ANTHROPIC_AUTH_TOKEN", raising=False)
    only_groq = Settings(_env_file=None, ANTHROPIC_API_KEY="", GROQ_API_KEY="g")  # type: ignore[call-arg]
    assert [p.name for p in build_gateway(only_groq).providers] == ["groq"]

    both = Settings(_env_file=None, ANTHROPIC_API_KEY="a", GROQ_API_KEY="g")  # type: ignore[call-arg]
    assert [p.name for p in build_gateway(both).providers] == ["anthropic", "groq"]

    neither = Settings(_env_file=None, ANTHROPIC_API_KEY="", GROQ_API_KEY="")  # type: ignore[call-arg]
    assert build_gateway(neither).providers == []
