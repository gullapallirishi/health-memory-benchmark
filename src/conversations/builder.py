"""Builds + validates the full case set (with regeneration on validation failure) and persists it.

Two files are written so the target-visible content and ground truth never share a file:
  cases.jsonl        - {case_id, user_messages}            (fed to the target model)
  ground_truth.jsonl - CaseMetadata incl. facts/answer keys (evaluator only)
"""
from __future__ import annotations

import random
from pathlib import Path

from src.config import BenchmarkSection
from src.conversations.conversation_validator import validate_case
from src.conversations.distractor_manager import DistractorPool
from src.conversations.few_shot import FewShotLibrary
from src.conversations.models import Case, CaseMetadata, TargetCase
from src.conversations.story_generator import CaseSpec, StoryGenerator, plan_cases
from src.dataset.schemas import MedicalProfile
from src.dataset.taxonomy import Taxonomy
from src.utils import DATA_DIR, derive_seed, read_jsonl, write_json, write_jsonl

CONV_DIR = DATA_DIR / "generated_conversations"


def build_cases(cfg: BenchmarkSection, profiles: list[MedicalProfile], tax: Taxonomy, pool: DistractorPool,
                few_shot: FewShotLibrary | None = None, specs: list[CaseSpec] | None = None,
                max_attempts: int = 8) -> tuple[list[Case], list[dict]]:
    gen = StoryGenerator(tax, cfg, pool, few_shot)
    specs = specs if specs is not None else plan_cases(cfg, profiles, tax)
    cases, rejected = [], []
    for i, spec in enumerate(specs):
        for attempt in range(max_attempts):
            seed = derive_seed("case", cfg.random_seed, i, attempt)
            case = gen.build_case(spec, seed)
            issues = validate_case(case, tax)
            if not issues:
                cases.append(case)
                break
            rejected.append({"spec_index": i, "attempt": attempt, "case_id": case.meta.case_id, "issues": issues})
    random.Random(derive_seed("order", cfg.random_seed)).shuffle(cases)
    return cases, rejected


def save_cases(cases: list[Case], out_dir: Path = CONV_DIR, extra_manifest: dict | None = None) -> None:
    write_jsonl(out_dir / "cases.jsonl", [c.target for c in cases])
    write_jsonl(out_dir / "ground_truth.jsonl", [c.meta for c in cases])
    if extra_manifest is not None:
        write_json(out_dir / "conversations_manifest.json", extra_manifest)


def load_cases(out_dir: Path = CONV_DIR) -> list[Case]:
    meta = {m["case_id"]: CaseMetadata(**m) for m in read_jsonl(Path(out_dir) / "ground_truth.jsonl")}
    return [Case(target=TargetCase(**t), meta=meta[t["case_id"]]) for t in read_jsonl(Path(out_dir) / "cases.jsonl")]
