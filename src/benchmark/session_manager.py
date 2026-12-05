"""One target-model session: feeds user messages strictly one at a time and records every turn."""
from __future__ import annotations

import time

from pydantic import BaseModel

from src.providers.base import MemoryAdapter, Provider, ProviderError
from src.utils import REDACTOR


class TurnRecord(BaseModel):
    turn_index: int
    user: str
    assistant: str | None
    input_tokens: int = 0
    output_tokens: int = 0
    tokens_estimated: bool = False
    latency_s: float = 0.0
    attempts: int = 1
    messages_sent: int = 0
    finish_reason: str | None = None
    error: str | None = None


async def run_session(provider: Provider, adapter: MemoryAdapter, user_messages: list[str],
                      system_prompt: str | None = None) -> tuple[list[TurnRecord], list[dict], str | None]:
    """Return (turn records, final transcript, error). Stops at the first unrecoverable API error.

    The model receives only: the neutral system prompt, prior user/assistant messages and the new user
    message. No case id, metadata or ground truth is ever included.
    """
    history: list[dict] = [{"role": "system", "content": system_prompt}] if system_prompt else []
    turns: list[TurnRecord] = []
    for i, msg in enumerate(user_messages):
        sys_part, convo = (history[:1], history[1:]) if system_prompt else ([], history)
        messages = sys_part + adapter.build_messages(convo, msg)
        t0 = time.perf_counter()
        try:
            res = await provider.chat(messages)
        except ProviderError as e:
            err = REDACTOR(f"turn {i}: {e}")
            turns.append(TurnRecord(turn_index=i, user=msg, assistant=None, attempts=e.attempts, messages_sent=len(messages),
                                    latency_s=time.perf_counter() - t0, error=err))
            history.append({"role": "user", "content": msg})
            return turns, history, err
        history += [{"role": "user", "content": msg}, {"role": "assistant", "content": res.text}]
        adapter.observe(msg, res.text)
        turns.append(TurnRecord(turn_index=i, user=msg, assistant=res.text, input_tokens=res.input_tokens,
                                output_tokens=res.output_tokens, tokens_estimated=res.tokens_estimated,
                                latency_s=res.latency_s, attempts=res.attempts, messages_sent=len(messages),
                                finish_reason=res.finish_reason))
    return turns, history, None
