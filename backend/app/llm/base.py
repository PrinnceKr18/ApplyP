"""Provider-neutral contract for structured LLM calls.

Agents never talk to a provider SDK directly: they ask for output that must validate against a
Pydantic model, and get back a validated instance (or a typed error).
"""

import copy
from dataclasses import dataclass
from typing import Any, Protocol

from pydantic import BaseModel


class LLMError(Exception):
    """Base class for LLM failures."""


class LLMUnavailableError(LLMError):
    """The provider is not configured or rejected our credentials. Another may be tried."""


class LLMRefusalError(LLMError):
    """The model declined the request."""


class LLMOutputError(LLMError):
    """The model's output was truncated or did not match the schema."""


class LLMTransientError(LLMError):
    """Rate limit, timeout or server error that survived the provider's retries."""


@dataclass(frozen=True)
class LLMResult[T: BaseModel]:
    value: T
    provider: str
    model: str
    input_tokens: int | None
    output_tokens: int | None


class LLMProvider(Protocol):
    name: str
    model: str

    async def generate_structured[T: BaseModel](
        self, *, system: str, user: str, schema: type[T], max_tokens: int
    ) -> LLMResult[T]: ...


def strict_json_schema(model: type[BaseModel]) -> dict[str, Any]:
    """JSON schema for structured-output APIs: every object closed, every property required.

    Optional fields stay nullable (``anyOf: [..., null]``), so "required" means "always present,
    possibly null" — the model must state explicitly that it found nothing.
    """
    schema = copy.deepcopy(model.model_json_schema())

    def walk(node: Any) -> None:
        if isinstance(node, dict):
            node.pop("default", None)
            node.pop("title", None)
            if node.get("type") == "object" and "properties" in node:
                node["additionalProperties"] = False
                node["required"] = list(node["properties"].keys())
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for item in node:
                walk(item)

    walk(schema)
    return schema
