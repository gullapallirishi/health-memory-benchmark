"""Provider abstraction + memory adapters."""
from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any

from pydantic import BaseModel

Message = dict[str, str]


class ChatResult(BaseModel):
    text: str
    input_tokens: int = 0
    output_tokens: int = 0
    tokens_estimated: bool = False
    latency_s: float = 0.0
    attempts: int = 1
    model: str | None = None
    finish_reason: str | None = None
    raw_usage: dict[str, Any] | None = None

    @property
    def total_tokens(self) -> int:
        return self.input_tokens + self.output_tokens


class ProviderError(Exception):
    def __init__(self, message: str, retryable: bool = False, status: int | None = None, attempts: int = 1):
        super().__init__(message)
        self.retryable = retryable
        self.status = status
        self.attempts = attempts


class Provider(ABC):
    """Common interface. ``chat`` receives the full chronological message list."""

    name: str

    @abstractmethod
    async def chat(self, messages: list[Message], **kwargs: Any) -> ChatResult: ...

    async def aclose(self) -> None:  # pragma: no cover - default no-op
        return None


class MemoryAdapter(ABC):
    """Decides what history is sent to the model each turn. Plug external memory systems in here.

    An adapter only ever sees the conversation itself (never metadata or ground truth).
    """

    name = "base"

    @abstractmethod
    def build_messages(self, history: list[Message], new_user_message: str) -> list[Message]: ...

    def observe(self, user: str, assistant: str) -> None:
        return None


class FullHistoryAdapter(MemoryAdapter):
    """Baseline: resend the entire conversation every turn (measures in-context retention)."""

    name = "full_history"

    def build_messages(self, history, new_user_message):
        return [*history, {"role": "user", "content": new_user_message}]


class SlidingWindowAdapter(MemoryAdapter):
    """Only the last ``window`` messages are sent (simulates truncated context)."""

    name = "sliding_window"

    def __init__(self, window: int = 20):
        self.window = window

    def build_messages(self, history, new_user_message):
        return [*history[-self.window:], {"role": "user", "content": new_user_message}]


def make_memory_adapter(cfg) -> MemoryAdapter:
    if cfg.type == "sliding_window":
        return SlidingWindowAdapter(cfg.window_messages)
    return FullHistoryAdapter()
