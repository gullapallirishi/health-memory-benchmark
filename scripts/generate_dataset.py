#!/usr/bin/env python
"""Generate the fictional medical-profile dataset (+ the three pilot profiles) and a validation report."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.config import ConfigError, load_config  # noqa: E402
from src.dataset.profile_generator import ProfileGenerator, build_pilot_profiles  # noqa: E402
from src.dataset.taxonomy import load_taxonomy  # noqa: E402
from src.dataset.validators import validate_dataset  # noqa: E402
from src.utils import DATA_DIR, write_json, write_jsonl  # noqa: E402

OUT = DATA_DIR / "medical_profiles"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--config", default="config/benchmark.yaml")
    ap.add_argument("--set", action="append", default=[], metavar="KEY=VALUE")
    ap.add_argument("--count", type=int, help="override benchmark.profiles.count")
    ap.add_argument("--out", default=str(OUT))
    a = ap.parse_args()
    try:
        cfg = load_config(a.config, a.set + ([f"benchmark.profiles.count={a.count}"] if a.count else []))
    except ConfigError as e:
        print(e, file=sys.stderr)
        return 2
    tax = load_taxonomy()
    gen = ProfileGenerator(tax, cfg.benchmark)
    profiles = gen.generate()
    pilots = build_pilot_profiles(gen)
    report = validate_dataset(profiles + pilots, tax)
    out = Path(a.out)
    write_jsonl(out / "profiles.jsonl", profiles)
    write_jsonl(out / "pilot_profiles.jsonl", pilots)
    report.update({"seed": cfg.benchmark.random_seed, "sampling": cfg.benchmark.sampling.model_dump(),
                   "taxonomy_version": tax.version, "taxonomy_hash": tax.file_hash,
                   "note": "All profiles are FICTIONAL. Tier weights are experimental, not epidemiological."})
    write_json(out / "dataset_manifest.json", report)
    print(json.dumps({k: report[k] for k in ("n_profiles", "primary_tier_counts", "multi_condition_profiles", "duplicate_ids")}))
    if report["invalid_profiles"] or report["duplicate_ids"]:
        print("INVALID PROFILES:", json.dumps(report["invalid_profiles"], indent=1), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
