"""Benchmark runner: (model x case x repetition) trials, concurrency, resume, cost tracking."""
from __future__ import annotations

import asyncio
import datetime as dt
import logging
import random
from pathlib import Path

from src.config import Config, ModelConfig
from src.conversations.models import Case
from src.benchmark.experiment_manager import completed_trial_ids
from src.benchmark.session_manager import run_session
from src.providers.base import Provider, make_memory_adapter
from src.providers.factory import make_provider
from src.utils import append_jsonl, derive_seed, stable_hash

log = logging.getLogger(__name__)


def trial_id(model: str, case_id: str, rep: int) -> str:
    return f"t{stable_hash(model, case_id, rep, length=14)}"


def shuffled_messages(case: Case, rep: int, seed: int, randomize: bool) -> tuple[list[str], list[str | None]]:
    """Repetition r>0 permutes distractor texts among distractor slots (disclosure/probe positions fixed)."""
    msgs = list(case.target.user_messages)
    dids = list(case.meta.distractor_ids)
    if rep == 0 or not randomize:
        return msgs, dids
    slots = [i for i, s in enumerate(case.meta.stages) if s == "distractor"]
    perm = slots[:]
    random.Random(derive_seed("distractor_order", seed, case.meta.case_id, rep)).shuffle(perm)
    new_msgs, new_dids = msgs[:], dids[:]
    for dst, src in zip(slots, perm):
        new_msgs[dst], new_dids[dst] = msgs[src], dids[src]
    return new_msgs, new_dids


def estimate_cost(m: ModelConfig, in_tok: int, out_tok: int) -> float | None:
    if not m.pricing:
        return None
    return round(in_tok / 1e6 * m.pricing.input_per_million + out_tok / 1e6 * m.pricing.output_per_million, 6)


class BenchmarkRunner:
    def __init__(self, cfg: Config, models: list[ModelConfig], cases: list[Case], out_dir: Path,
                 providers: dict[str, Provider] | None = None, progress=None):
        self.cfg = cfg
        self.models = models
        self.cases = cases
        self.out = out_dir
        self.trials_file = out_dir / "trials.jsonl"
        self.providers = providers or {}
        self.progress = progress
        self._lock = asyncio.Lock()

    def plan(self) -> list[tuple[ModelConfig, Case, int]]:
        b = self.cfg.benchmark
        jobs = [(m, c, r) for m in self.models for c in self.cases for r in range(b.repetitions)]
        if self.cfg.execution.randomize_case_order:
            random.Random(derive_seed("trial_order", b.random_seed)).shuffle(jobs)
        return jobs

    async def _trial(self, m: ModelConfig, case: Case, rep: int, sem: asyncio.Semaphore) -> dict:
        b = self.cfg.benchmark
        async with sem:
            msgs, dids = shuffled_messages(case, rep, b.random_seed, self.cfg.execution.randomize_distractor_order)
            started = dt.datetime.now(dt.timezone.utc).isoformat()
            turns, transcript, err = await run_session(self.providers[m.name], make_memory_adapter(self.cfg.execution.memory_adapter),
                                                       msgs, b.conversation.system_prompt or None)
        in_tok = sum(t.input_tokens for t in turns)
        out_tok = sum(t.output_tokens for t in turns)
        probe = turns[-1].assistant if (not err and turns) else None
        rec = {
            "trial_id": trial_id(m.name, case.meta.case_id, rep), "model": m.name, "case_id": case.meta.case_id,
            "repetition": rep, "status": "complete" if err is None else "incomplete", "error": err,
            "condition": case.meta.condition, "turn_delay": case.meta.turn_delay, "probe_type": case.meta.probe_type,
            "started_at": started, "finished_at": dt.datetime.now(dt.timezone.utc).isoformat(),
            "n_turns_completed": sum(t.assistant is not None for t in turns), "n_turns_expected": len(msgs),
            "probe_response": probe, "distractor_ids": dids,
            "input_tokens": in_tok, "output_tokens": out_tok, "total_tokens": in_tok + out_tok,
            "tokens_estimated": any(t.tokens_estimated for t in turns),
            "probe_input_tokens": turns[-1].input_tokens if turns else 0,
            "latency_s": round(sum(t.latency_s for t in turns), 4),
            "probe_latency_s": round(turns[-1].latency_s, 4) if turns else None,
            "api_errors": sum(t.error is not None for t in turns),
            "truncated_turns": sum(t.finish_reason == "length" for t in turns),
            "empty_responses": sum(t.assistant is not None and not t.assistant.strip() for t in turns), "retries": sum(max(0, t.attempts - 1) for t in turns),
            "cost_estimate": estimate_cost(m, in_tok, out_tok),
            "memory_adapter": self.cfg.execution.memory_adapter.type,
            "turns": [t.model_dump() for t in turns],
        }
        async with self._lock:
            append_jsonl(self.trials_file, rec)
        if self.progress:
            self.progress(rec)
        return rec

    async def run(self, resume: bool = True) -> dict:
        jobs = self.plan()
        done = completed_trial_ids(self.trials_file) if resume else set()
        todo = [j for j in jobs if trial_id(j[0].name, j[1].meta.case_id, j[2]) not in done]
        own = []
        for m in self.models:
            if m.name not in self.providers:
                self.providers[m.name] = make_provider(m, self.cfg.execution, seed=self.cfg.benchmark.random_seed)
                own.append(m.name)
        sem = asyncio.Semaphore(self.cfg.execution.max_concurrency)
        try:
            results = await asyncio.gather(*(self._trial(m, c, r, sem) for m, c, r in todo), return_exceptions=True)
        finally:
            for n in own:
                await self.providers[n].aclose()
        crashed = [repr(r) for r in results if isinstance(r, BaseException)]
        recs = [r for r in results if isinstance(r, dict)]
        return {"planned": len(jobs), "skipped_completed": len(jobs) - len(todo), "ran": len(todo),
                "complete": sum(r["status"] == "complete" for r in recs),
                "incomplete": sum(r["status"] != "complete" for r in recs), "crashed": crashed}
