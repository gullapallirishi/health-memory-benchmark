#!/usr/bin/env python
"""Build CSV/JSON/JSONL exports and an HTML report for a graded run."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.analytics.reporting import generate_report  # noqa: E402
from src.utils import RESULTS_DIR  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--run-id", required=True)
    a = ap.parse_args()
    if not (RESULTS_DIR / "graded" / a.run_id / "grades.jsonl").exists():
        print(f"run {a.run_id} not graded - run scripts/grade_results.py first", file=sys.stderr)
        return 2
    out = generate_report(a.run_id)
    print(f"wrote {out}/report.html and CSV/JSON/JSONL exports")
    print("dashboard: streamlit run src/dashboard/app.py")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
