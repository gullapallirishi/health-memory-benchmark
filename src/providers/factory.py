"""Build providers from model config."""
from __future__ import annotations

from src.config import ExecutionConfig, ModelConfig
from src.providers.base import Provider


def make_provider(m: ModelConfig, execution: ExecutionConfig | None = None, seed: int = 0) -> Provider:
    ex = execution or ExecutionConfig()
    if m.provider == "mock":
        from src.providers.mock import MockProvider
        return MockProvider(m.name, m.mock_profile, seed=seed)
    m.check_credentials()
    from src.providers.openai_compatible import OpenAICompatibleProvider
    r = m.resolve()
    return OpenAICompatibleProvider(
        name=m.name, base_url=r["base_url"], api_key=r["api_key"], model=r["model"], temperature=m.temperature,
        max_tokens=m.max_tokens, timeout=m.timeout or ex.request_timeout,
        max_retries=ex.max_retries if m.max_retries is None else m.max_retries, backoff=ex.retry_backoff_seconds,
        rpm=ex.requests_per_minute, extra_params=m.extra_params, api_secret=r["api_secret"])
