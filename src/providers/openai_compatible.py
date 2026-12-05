"""OpenAI-compatible chat-completions client (works with Modal / vLLM / OpenAI-style endpoints)."""
from __future__ import annotations

import asyncio
import random
import time
from typing import Any

import httpx
from urllib.parse import urlparse

from src.providers.base import ChatResult, Message, Provider, ProviderError
from src.utils import REDACTOR, approx_tokens

RETRYABLE_STATUS = {408, 409, 425, 429, 500, 502, 503, 504}


class RateLimiter:
    """Simple async min-interval limiter (requests per minute)."""

    def __init__(self, rpm: float | None):
        self.interval = 60.0 / rpm if rpm else 0.0
        self._lock = asyncio.Lock()
        self._next = 0.0

    async def wait(self) -> None:
        if not self.interval:
            return
        async with self._lock:
            now = time.monotonic()
            if self._next > now:
                await asyncio.sleep(self._next - now)
            self._next = max(now, self._next) + self.interval


class OpenAICompatibleProvider(Provider):
    def __init__(self, name: str, base_url: str, api_key: str, model: str, temperature: float = 0.0,
                 max_tokens: int = 512, timeout: float = 120, max_retries: int = 3, backoff: float = 2.0,
                 rpm: float | None = None, extra_params: dict[str, Any] | None = None, api_secret: str | None = None,
                 transport: httpx.AsyncBaseTransport | None = None, sleep=asyncio.sleep):
        self.name = name
        self.model = model
        self.temperature = temperature
        self.max_tokens = max_tokens
        self.max_retries = max_retries
        self.backoff = backoff
        self.extra = extra_params or {}
        self.limiter = RateLimiter(rpm)
        self._sleep = sleep
        REDACTOR.add(api_key)
        if api_secret:  # Modal proxy auth (https://modal.com/docs/guide/webhook-proxy-auth)
            REDACTOR.add(api_secret)
            auth = {"Modal-Key": api_key, "Modal-Secret": api_secret}
        else:
            auth = {"Authorization": f"Bearer {api_key}"}
        url = base_url.rstrip("/")
        if not url.endswith("/chat/completions") and not urlparse(url).path.strip("/"):
            url += "/v1"  # bare host (e.g. a Modal URL) -> OpenAI-style routes live under /v1
        self.endpoint = url if url.endswith("/chat/completions") else f"{url}/chat/completions"
        self.client = httpx.AsyncClient(timeout=timeout, transport=transport,
                                        headers={**auth, "Content-Type": "application/json"})

    async def chat(self, messages: list[Message], **kwargs: Any) -> ChatResult:
        body = {"model": self.model, "messages": messages, "temperature": kwargs.get("temperature", self.temperature),
                "max_tokens": kwargs.get("max_tokens", self.max_tokens), **self.extra}
        last: ProviderError | None = None
        for attempt in range(1, self.max_retries + 2):
            await self.limiter.wait()
            t0 = time.perf_counter()
            try:
                r = await self.client.post(self.endpoint, json=body)
                latency = time.perf_counter() - t0
                if r.status_code >= 400:
                    msg = REDACTOR(r.text[:300])
                    raise ProviderError(f"HTTP {r.status_code}: {msg}", retryable=r.status_code in RETRYABLE_STATUS,
                                        status=r.status_code)
                data = r.json()
                choice = data["choices"][0]
                text = (choice.get("message") or {}).get("content") or ""
                usage = data.get("usage") or {}
                est = not usage
                return ChatResult(
                    text=text, latency_s=latency, attempts=attempt, model=data.get("model", self.model),
                    finish_reason=choice.get("finish_reason"), raw_usage=usage or None, tokens_estimated=est,
                    input_tokens=usage.get("prompt_tokens") or sum(approx_tokens(m["content"]) for m in messages),
                    output_tokens=usage.get("completion_tokens") or approx_tokens(text))
            except ProviderError as e:
                last = e
            except (httpx.TimeoutException, httpx.TransportError) as e:
                last = ProviderError(f"{type(e).__name__}: {REDACTOR(str(e))}", retryable=True)
            except (ValueError, KeyError, IndexError) as e:
                last = ProviderError(f"malformed response: {REDACTOR(str(e))}", retryable=True)
            last.attempts = attempt
            if not last.retryable or attempt > self.max_retries:
                break
            delay = self.backoff * (2 ** (attempt - 1)) * (0.75 + 0.5 * random.random())
            await self._sleep(delay)
        assert last is not None
        raise last

    async def aclose(self) -> None:
        await self.client.aclose()
