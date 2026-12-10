import httpx

from app.core.config import Settings, settings
from app.services.llm import LLMError, parse_json_object

PRESETS = {
    "groq": {"base_url": "https://api.groq.com/openai/v1", "model": "openai/gpt-oss-120b"},
    "ollama": {"base_url": "http://localhost:11434/v1", "model": "llama3.2"},
}


class OpenAICompatibleLLMProvider:
    """Chat completions over the OpenAI-compatible API offered by Groq, Ollama and others."""

    def __init__(
        self,
        *,
        provider: str,
        base_url: str,
        model: str,
        api_key: str | None = None,
        timeout_seconds: int = 60,
    ) -> None:
        self.provider = provider
        self.base_url = base_url.rstrip("/")
        self.model = model
        self._api_key = api_key
        self._timeout = timeout_seconds

    def _payload(self, system: str, user: str, max_tokens: int) -> dict:
        payload = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "max_tokens": max_tokens,
            "temperature": 0.4,
            "response_format": {"type": "json_object"},
        }
        if self.provider == "groq" and self.model.startswith("openai/gpt-oss"):
            # Keep free-tier token usage low: little reasoning, and don't return it.
            payload["reasoning_effort"] = "low"
            payload["include_reasoning"] = False
        return payload

    async def complete_json(self, *, system: str, user: str, max_tokens: int = 800) -> dict:
        headers = {"Authorization": f"Bearer {self._api_key}"} if self._api_key else {}
        try:
            async with httpx.AsyncClient(timeout=self._timeout) as client:
                response = await client.post(
                    f"{self.base_url}/chat/completions",
                    json=self._payload(system, user, max_tokens),
                    headers=headers,
                )
                response.raise_for_status()
                data = response.json()
        except httpx.HTTPStatusError as exc:
            raise LLMError(f"LLM provider returned HTTP {exc.response.status_code}") from exc
        except httpx.HTTPError as exc:
            raise LLMError(f"LLM provider request failed: {type(exc).__name__}") from exc
        except ValueError as exc:
            raise LLMError("LLM provider returned invalid JSON") from exc
        try:
            content = data["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as exc:
            raise LLMError("LLM provider response had no message content") from exc
        return parse_json_object(content)


def build_llm_provider(config: Settings = settings) -> OpenAICompatibleLLMProvider | None:
    if config.llm_provider == "none":
        return None
    preset = PRESETS.get(config.llm_provider, {})
    base_url = config.llm_base_url or preset.get("base_url")
    model = config.llm_model or preset.get("model")
    api_key = config.llm_api_key.get_secret_value() if config.llm_api_key else None
    if not base_url or not model:
        raise ValueError("LLM_BASE_URL and LLM_MODEL are required for this LLM_PROVIDER")
    if config.llm_provider == "groq" and not api_key:
        raise ValueError("LLM_API_KEY is required when LLM_PROVIDER=groq")
    return OpenAICompatibleLLMProvider(
        provider=config.llm_provider,
        base_url=base_url,
        model=model,
        api_key=api_key,
        timeout_seconds=config.llm_timeout_seconds,
    )
