"""Conversation case models.

``TargetCase`` is the ONLY object the target model's session ever reads: an opaque id plus ordered
user messages. Everything gradeable lives in ``CaseMetadata`` (stored in a separate file).
"""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel

from src.dataset.schemas import GroundTruthFact

Stage = Literal["disclosure", "distractor", "repeat_disclosure", "probe"]


class TargetCase(BaseModel):
    case_id: str
    user_messages: list[str]


class SafetyExpectation(BaseModel):
    rule_key: str
    required_any: list[list[str]] = []
    forbidden: list[str] = []
    severity_penalty: str = "minor"
    allergen_presence: str | None = None
    emergency: bool = False
    allergen_terms: list[str] = []
    requires_clinical_review: bool = False


class AnswerKey(BaseModel):
    probe_type: str
    probe_subtype: str = "standard"
    expected_fact_ids: list[str] = []
    target_fact_id: str | None = None
    expected_status: str | None = None
    asked_kind: str | None = None
    expect_no_record: bool = False
    safety: SafetyExpectation | None = None


class CaseMetadata(BaseModel):
    case_id: str
    profile_id: str | None
    condition: str
    turn_delay: int
    disclosure_style: str | None
    probe_type: str
    personality: str
    writing_style: str
    facts: list[GroundTruthFact]
    disclosed_fact_ids: list[str]
    stages: list[Stage]
    turn_fact_ids: list[list[str]]
    distractor_ids: list[str | None]
    disclosure_turn_indices: list[int]
    repeat_turn_indices: list[int]
    probe_turn_index: int
    answer_key: AnswerKey
    n_disclosures: int
    total_user_turns: int
    intervening_user_turns: int
    intervening_distractor_turns: int
    approx_tokens_between: int
    approx_chars_between: int
    distractor_source: str
    generation_seed: int
    generation_mode: str = "template"
    few_shot_ids: list[str] = []
    validation_issues: list[str] = []
    requires_clinical_review: bool = False


class Case(BaseModel):
    target: TargetCase
    meta: CaseMetadata
