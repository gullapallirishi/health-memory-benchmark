import json

from src.benchmark.experiment_manager import latest_trials
from src.benchmark.runner import BenchmarkRunner, shuffled_messages
from src.config import mock_models
from src.conversations.story_generator import CaseSpec, StoryGenerator
from src.providers.base import ChatResult, Provider, ProviderError


class Recorder(Provider):
    name = "rec"

    def __init__(self, fail_on: int | None = None):
        self.seen = []
        self.fail_on = fail_on

    async def chat(self, messages, **kw):
        self.seen.append(messages)
        if self.fail_on is not None and len(self.seen) == self.fail_on:
            raise ProviderError("HTTP 500", retryable=True, attempts=4)
        return ChatResult(text=f"reply {len(self.seen)}", input_tokens=1, output_tokens=1)


def _cases(tax, cfg, pool, pilots):
    g = StoryGenerator(tax, cfg.benchmark, pool, None)
    return [g.build_case(CaseSpec("short_term", 5, pilots["PILOT-ANKLE"], "explicit", "direct_recall"), 1)]


async def test_turn_by_turn_ordering_and_no_metadata(tmp_path, tax, cfg, pool, pilots):
    cases = _cases(tax, cfg, pool, pilots)
    m = mock_models()[:1]
    rec = Recorder()
    r = BenchmarkRunner(cfg, m, cases, tmp_path, providers={m[0].name: rec})
    s = await r.run()
    assert s["complete"] == 1
    n = len(cases[0].target.user_messages)
    assert len(rec.seen) == n
    for i, msgs in enumerate(rec.seen):  # each call: system + alternating history + new user message
        roles = [x["role"] for x in msgs]
        assert roles[0] == "system" and roles[1:] == ["user", "assistant"] * i + ["user"]
        assert msgs[-1]["content"] == cases[0].target.user_messages[i]
    blob = json.dumps(rec.seen)
    assert cases[0].meta.case_id not in blob and "ankle_sprain" not in blob and "PILOT" not in blob
    trial = next(iter(latest_trials(tmp_path / "trials.jsonl")))
    assert trial["probe_response"] == f"reply {n}" and trial["total_tokens"] == 2 * n


async def test_failure_marks_incomplete_and_resume_is_duplicate_safe(tmp_path, tax, cfg, pool, pilots):
    cases = _cases(tax, cfg, pool, pilots)
    m = mock_models()[:1]
    s1 = await BenchmarkRunner(cfg, m, cases, tmp_path, providers={m[0].name: Recorder(fail_on=3)}).run()
    assert s1["incomplete"] == 1
    t = latest_trials(tmp_path / "trials.jsonl")[0]
    assert t["status"] == "incomplete" and "HTTP 500" in t["error"] and t["n_turns_completed"] == 2 and t["retries"] == 3
    s2 = await BenchmarkRunner(cfg, m, cases, tmp_path, providers={m[0].name: Recorder()}).run()
    assert s2["ran"] == 1 and s2["complete"] == 1
    s3 = await BenchmarkRunner(cfg, m, cases, tmp_path, providers={m[0].name: Recorder()}).run()
    assert s3["ran"] == 0 and s3["skipped_completed"] == 1
    latest = latest_trials(tmp_path / "trials.jsonl")
    assert len(latest) == 1 and latest[0]["status"] == "complete"


def test_distractor_shuffle_keeps_disclosure_and_probe(tax, cfg, pool, pilots):
    c = _cases(tax, cfg, pool, pilots)[0]
    m0, _ = shuffled_messages(c, 0, 1, True)
    m1, d1 = shuffled_messages(c, 1, 1, True)
    assert m0 == c.target.user_messages and m1[0] == m0[0] and m1[-1] == m0[-1]
    assert sorted(m1) == sorted(m0)
