import json
import re
from typing import Protocol, runtime_checkable


class LLMError(Exception):
    """An LLM provider failed or returned an unusable answer."""


class LLMNotConfiguredError(LLMError):
    """No LLM provider is configured."""


@runtime_checkable
class LLMProvider(Protocol):
    """Asynchronous port for chat-style language models.

    Implementations return a parsed JSON object and translate transport or
    parsing failures into LLMError.
    """

    async def complete_json(self, *, system: str, user: str, max_tokens: int = 800) -> dict:
        ...


_JSON_BLOCK = re.compile(r"\{.*\}", re.DOTALL)


def parse_json_object(text: str) -> dict:
    """Parse a JSON object, tolerating code fences or prose around it."""
    match = _JSON_BLOCK.search(text or "")
    if not match:
        raise LLMError("LLM answer did not contain a JSON object")
    try:
        value = json.loads(match.group(0))
    except ValueError as exc:
        raise LLMError("LLM answer was not valid JSON") from exc
    if not isinstance(value, dict):
        raise LLMError("LLM answer was not a JSON object")
    return value
