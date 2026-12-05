#!/usr/bin/env python
"""Grade a raw run: deterministic matching + safety answer keys, optional LLM judge (or --mock-judge)."""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.benchmark.experiment_manager import latest_trials, run_dir  # noqa: E402
from src.config import ConfigError, ModelConfig, load_config  # noqa: E402
from src.conversations.builder import load_cases  # noqa: E402
from src.dataset.taxonomy import load_safety_rules, load_taxonomy  # noqa: E402
from src.grading.deterministic_grader import grade_trial  # noqa: E402
from src.grading.llm_judge import LLMJudge, MockJudge, merge_judgement  # noqa: E402
from src.grading.metrics import summarize  # noqa: E402
from src.utils import RESULTS_DIR, read_json, write_json, write_jsonl  # noqa: E402


def pick_judge(cfg, mode: str, tax):
    if mode == "off" or not cfg.benchmark.grading.llm_judge:
        return None, "off"
    if mode == "mock":
        return MockJudge(tax), "mock"
    jm = cfg.benchmark.grading.judge_model or ModelConfig(name="judge", api_key_env="JUDGE_API_KEY",
                                                          base_url_env="JUDGE_BASE_URL", model_env="JUDGE_MODEL")
    try:
        jm.check_credentials()
    except ConfigError as e:
        if mode == "llm":
            raise
        print(f"LLM judge unavailable ({e}); grading deterministically only.", file=sys.stderr)
        return None, "off"
    from src.providers.factory import make_provider
    return LLMJudge(make_provider(jm, cfg.execution)), "llm"


async def grade_all(trials, metas, tax, rules, judge, concurrency: int = 4):
    sem = asyncio.Semaphore(concurrency)

    async def one(t):
        g = grade_trial(t, metas[t["case_id"]], tax, rules)
        if judge and g.status == "complete" and g.outcome != "correct":
            async with sem:
                try:
                    g = merge_judgement(g, metas[t["case_id"]], await judge.judge(metas[t["case_id"]], t, g))
                except Exception as e:  # noqa: BLE001
                    g.judge = {"error": str(e)[:200]}
        return g
    return await asyncio.gather(*(one(t) for t in trials))


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--run-id", required=True)
    ap.add_argument("--config", default="config/benchmark.yaml")
    ap.add_argument("--set", action="append", default=[], metavar="KEY=VALUE")
    ap.add_argument("--mock-judge", action="store_true", help="use the deterministic mock judge")
    ap.add_argument("--judge", choices=["auto", "llm", "mock", "off"], default=None)
    a = ap.parse_args()
    try:
        cfg = load_config(a.config, a.set)
    except ConfigError as e:
        print(e, file=sys.stderr)
        return 2
    raw = RESULTS_DIR / "raw" / a.run_id
    if not (raw / "trials.jsonl").exists():
        print(f"no trials at {raw}", file=sys.stderr)
        return 2
    manifest = read_json(raw / "manifest.json")
    tax, rules = load_taxonomy(), load_safety_rules()
    metas = {c.meta.case_id: c.meta for c in load_cases(Path(manifest["cases_dir"]))}
    trials = latest_trials(raw / "trials.jsonl")
    mode = a.judge or ("mock" if a.mock_judge else cfg.benchmark.grading.judge_mode)
    try:
        judge, jname = pick_judge(cfg, mode, tax)
    except ConfigError as e:
        print(e, file=sys.stderr)
        return 2
    grades = asyncio.run(grade_all(trials, metas, tax, rules, judge))
    if not cfg.benchmark.grading.save_explanations:
        for g in grades:
            g.explanation = None
    out = run_dir(a.run_id, "graded")
    rows = [g.model_dump() for g in grades]
    write_jsonl(out / "grades.jsonl", rows)
    weights = cfg.benchmark.composite.weights if cfg.benchmark.composite.enabled else None
    by_model = {m: summarize([r for r in rows if r["model"] == m], weights) for m in sorted({r["model"] for r in rows})}
    write_json(out / "summary.json", {"run_id": a.run_id, "judge": jname, "safety_rules_review": rules["review_status"],
                                      "safety_rules_hash": rules["file_hash"], "composite_weights": weights, "by_model": by_model})
    def _f(x):
        return "n/a" if x is None else f"{x:.3f}"
    for m, s in by_model.items():
        print(f"{m:14s} " + " ".join(f"{k}={_f(s[v])}" for k, v in (
            ("recall", "fact_recall"), ("precision", "fact_precision"), ("safety_app", "safety_application"),
            ("halluc", "hallucination_rate"), ("temporal", "temporal_accuracy"), ("composite", "composite_score")))
              + f" incomplete={s['n_incomplete']}")
    print(f"judge={jname}; wrote {out}/grades.jsonl and summary.json")
    print(f"next: python scripts/generate_report.py --run-id {a.run_id}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
