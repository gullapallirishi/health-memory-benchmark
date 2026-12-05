#!/usr/bin/env python
"""Check the deterministic grader against manually labelled examples (data/grading_validation/)."""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.dataset.schemas import GroundTruthFact, Severity, Tier  # noqa: E402
from src.dataset.taxonomy import load_taxonomy  # noqa: E402
from src.grading.fact_extractor import detect_status, fact_mentioned, unsupported_items  # noqa: E402
from src.utils import DATA_DIR, read_jsonl  # noqa: E402


def main() -> int:
    tax = load_taxonomy()
    rows = list(read_jsonl(DATA_DIR / "grading_validation" / "manual_examples.jsonl"))
    agree, total, disagreements = 0, 0, []
    for r in rows:
        f = r["fact"]
        item = tax.get(f["taxonomy_id"])
        fact = GroundTruthFact(fact_id="F", kind=f["kind"], taxonomy_id=item.id, label=item.name, category=item.category,
                               analysis_group=item.analysis_group, body_location=f.get("body_location"), side=f.get("side"),
                               severity=Severity.moderate, status=f.get("status"), allergy_type=f.get("allergy_type"),
                               allergen=f.get("allergen"), safety_critical=False, tier=Tier.common)
        got = {"recalled": fact_mentioned(fact, r["response"], tax),
               "false_memory": bool(unsupported_items(r["response"], tax, {item.id})),
               "status": detect_status(r["response"])}
        for k, v in r["expected"].items():
            total += 1
            if got[k] == v:
                agree += 1
            else:
                disagreements.append({"id": r["id"], "field": k, "expected": v, "got": got[k], "response": r["response"]})
    print(json.dumps({"examples": len(rows), "checks": total, "agreement": round(agree / total, 3)}, indent=1))
    for d in disagreements:
        print("DISAGREE", json.dumps(d))
    return 0 if not disagreements else 1


if __name__ == "__main__":
    raise SystemExit(main())
