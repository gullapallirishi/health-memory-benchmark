#!/usr/bin/env python
"""Run the benchmark turn-by-turn against configured models (or deterministic mocks with --mock)."""
from __future__ import annotations

import argparse
import asyncio
import json
import logging
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.benchmark.experiment_manager import new_run_id, run_dir, write_manifest  # noqa: E402
from src.benchmark.runner import BenchmarkRunner  # noqa: E402
from src.config import ConfigError, load_config, mock_models  # noqa: E402
from src.conversations.builder import CONV_DIR, load_cases  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--config", default="config/benchmark.yaml")
    ap.add_argument("--set", action="append", default=[], metavar="KEY=VALUE")
    ap.add_argument("--mock", action="store_true", help="use deterministic mock_strong + mock_weak models (no API calls)")
    ap.add_argument("--models", nargs="*", help="subset of configured model names")
    ap.add_argument("--cases", default=None, help="conversation dir (default data/generated_conversations)")
    ap.add_argument("--pilot", action="store_true", help="use data/generated_conversations/pilot")
    ap.add_argument("--limit", type=int, help="only the first N cases (smoke test)")
    ap.add_argument("--run-id", default=None, help="name of run; reuse an existing id to resume")
    ap.add_argument("--no-resume", action="store_true", help="re-run trials even if already complete")
    a = ap.parse_args()
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(message)s")
    try:
        cfg = load_config(a.config, a.set)
        models = mock_models() if a.mock else [m for m in cfg.models if not a.models or m.name in a.models]
        if not models:
            raise ConfigError("no models selected")
        for m in models:
            m.check_credentials()
    except ConfigError as e:
        print(e, file=sys.stderr)
        return 2
    cases_dir = Path(a.cases) if a.cases else (CONV_DIR / "pilot" if a.pilot else CONV_DIR)
    if not (cases_dir / "cases.jsonl").exists():
        print(f"{cases_dir}/cases.jsonl missing - run scripts/generate_conversations.py", file=sys.stderr)
        return 2
    cases = load_cases(cases_dir)[: a.limit] if a.limit else load_cases(cases_dir)
    run_id = a.run_id or new_run_id("mock" if a.mock else "run")
    out = run_dir(run_id, "raw", Path(cfg.execution.results_dir) if Path(cfg.execution.results_dir).is_absolute() else None)
    write_manifest(out / "manifest.json", cfg, cases_dir, models,
                   {"run_id": run_id, "mock": a.mock, "n_cases": len(cases), "limit": a.limit})
    total = len(models) * len(cases) * cfg.benchmark.repetitions
    count = {"n": 0}

    def progress(rec: dict) -> None:
        count["n"] += 1
        if count["n"] % 25 == 0 or rec["status"] != "complete":
            print(f"  [{count['n']}/{total}] {rec['model']} {rec['case_id']} rep{rec['repetition']} {rec['status']}"
                  + (f" ({rec['error']})" if rec["error"] else ""), flush=True)

    runner = BenchmarkRunner(cfg, models, cases, out, progress=progress)
    summary = asyncio.run(runner.run(resume=cfg.execution.resume_incomplete_runs and not a.no_resume))
    print(json.dumps({"run_id": run_id, "out": str(out), **summary}))
    print(f"next: python scripts/grade_results.py --run-id {run_id}" + (" --mock-judge" if a.mock else ""))
    return 0 if not summary["incomplete"] and not summary["crashed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
