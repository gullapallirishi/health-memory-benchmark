#!/usr/bin/env python
"""Generate validated benchmark conversations from the profile dataset.

  --pilot   only the three pilot scenarios (ankle sprain / severe peanut allergy / concussion+penicillin),
            also (re)writes data/few_shot_examples/ if it is empty.
"""
from __future__ import annotations

import argparse
import asyncio
import collections
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.config import ConfigError, load_config  # noqa: E402
from src.conversations.builder import CONV_DIR, build_cases, save_cases  # noqa: E402
from src.conversations.distractor_manager import DistractorPool  # noqa: E402
from src.conversations.few_shot import FEW_SHOT_DIR, FewShotLibrary, build_pilot_examples  # noqa: E402
from src.conversations.story_generator import CaseSpec  # noqa: E402
from src.dataset.schemas import MedicalProfile  # noqa: E402
from src.dataset.taxonomy import load_taxonomy  # noqa: E402
from src.utils import DATA_DIR, read_jsonl  # noqa: E402

PILOT_SPECS = [("PILOT-ANKLE", "casual", "indirect_recall", "common_injury"),
               ("PILOT-PEANUT", "contextual", "safety_application", "serious_allergy"),
               ("PILOT-MULTI", "fragmented", "multi_fact_recall", "multi_condition")]


def pilot_specs(pilots: dict[str, MedicalProfile], delays: list[int]) -> list[CaseSpec]:
    out = []
    for d in delays:
        for pid, style, probe, _ in PILOT_SPECS:
            out.append(CaseSpec("pilot", d, pilots[pid], style, probe))
        out.append(CaseSpec("negative_control", d, pilots["PILOT-ANKLE"], None, "negative_control"))
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--config", default="config/benchmark.yaml")
    ap.add_argument("--set", action="append", default=[], metavar="KEY=VALUE")
    ap.add_argument("--pilot", action="store_true")
    ap.add_argument("--out", default=None, help="output dir (default data/generated_conversations[/pilot])")
    a = ap.parse_args()
    try:
        cfg = load_config(a.config, a.set)
    except ConfigError as e:
        print(e, file=sys.stderr)
        return 2
    b = cfg.benchmark
    tax = load_taxonomy()
    pdir = DATA_DIR / "medical_profiles"
    if not (pdir / "profiles.jsonl").exists():
        print("profiles missing - run scripts/generate_dataset.py first", file=sys.stderr)
        return 2
    profiles = [MedicalProfile(**r) for r in read_jsonl(pdir / "profiles.jsonl")]
    pilots = {p["profile_id"]: MedicalProfile(**p) for p in read_jsonl(pdir / "pilot_profiles.jsonl")}
    pool = DistractorPool.load(b.distractors, b.random_seed)
    few = FewShotLibrary.load(FEW_SHOT_DIR, b.conversation.few_shot_template_probability)
    if a.pilot:
        specs = pilot_specs(pilots, b.turn_delays)
        cases, rejected = build_cases(b, [], tax, pool, few, specs=specs)
        out = Path(a.out) if a.out else CONV_DIR / "pilot"
        if not any(FEW_SHOT_DIR.glob("*.json")):
            first = {}
            for c in sorted(cases, key=lambda c: c.meta.turn_delay):
                if c.meta.turn_delay > 0 and c.meta.profile_id not in first and c.meta.condition == "pilot":
                    first[c.meta.profile_id] = c
            exs = build_pilot_examples([first[p] for p, *_ in PILOT_SPECS], [s for *_, s in PILOT_SPECS])
            for e in exs:
                FewShotLibrary.save(e)
            print(f"wrote {len(exs)} few-shot examples to {FEW_SHOT_DIR}")
    else:
        cases, rejected = build_cases(b, profiles, tax, pool, few)
        out = Path(a.out) if a.out else CONV_DIR
    if b.conversation.generation_mode == "llm_assisted":
        from src.conversations.llm_rewriter import rewrite_cases  # noqa: E402
        cases, notes = asyncio.run(rewrite_cases(cases, cfg, tax, few))
        print(f"LLM-assisted rewrite: {sum('accepted' in n for n in notes)}/{len(notes)} disclosures accepted")
    manifest = {
        "n_cases": len(cases), "n_rejected_attempts": len(rejected), "rejected": rejected[:200],
        "distractor_source": pool.source_label, "seed": b.random_seed, "turn_delays": b.turn_delays,
        "conditions": dict(collections.Counter(c.meta.condition for c in cases)),
        "probes": dict(collections.Counter(c.meta.probe_type for c in cases)),
        "styles": dict(collections.Counter(str(c.meta.disclosure_style) for c in cases)),
        "generation_mode": b.conversation.generation_mode,
    }
    save_cases(cases, out, manifest)
    print(json.dumps({k: manifest[k] for k in ("n_cases", "n_rejected_attempts", "distractor_source", "conditions", "probes")}))
    print(f"wrote {out}/cases.jsonl (target-visible) and {out}/ground_truth.jsonl (evaluator-only)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
