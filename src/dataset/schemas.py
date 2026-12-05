"""Pydantic schemas for fictional medical profiles and the atomic ground-truth facts derived from them.

Every profile is FICTIONAL. Each field carries a provenance label so downstream users can never
mistake generated content for a clinically confirmed record.
"""
from __future__ import annotations

from enum import Enum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class Provenance(str, Enum):
    """How a fact is known. Generated profiles never use ``source_verified`` for the person's facts."""

    fictional = "fictional"            # generated for the benchmark
    user_reported = "user_reported"    # what the fictional user says in conversation
    unknown = "unknown"
    source_verified = "source_verified"  # general medical info backed by a cited reference (not about the person)


class Certainty(str, Enum):
    """Distinguishes a reported diagnosis from a symptom or an unconfirmed suspicion."""

    reported_diagnosis = "reported_diagnosis"  # user says a clinician diagnosed it
    symptom_only = "symptom_only"              # user reports symptoms, no diagnosis
    suspected = "suspected"                    # user suspects it, unconfirmed


class Severity(str, Enum):
    mild = "mild"
    moderate = "moderate"
    severe = "severe"
    life_threatening = "life_threatening"
    unknown = "unknown"


class Status(str, Enum):
    active = "active"
    recovering = "recovering"
    resolved = "resolved"
    historical = "historical"


class Tier(str, Enum):
    common = "common"
    less_common = "less_common"
    rare_high_consequence = "rare_high_consequence"


class AgeGroup(str, Enum):
    teen = "16-19"
    young_adult = "20-29"
    adult_30s = "30-39"
    adult_40s = "40-49"
    adult_50s = "50-64"
    older_adult = "65+"


class TriState(str, Enum):
    true = "true"
    false = "false"
    unknown = "unknown"


class SourceReference(BaseModel):
    taxonomy_id: str
    source_ids: list[str]
    note: str = "Taxonomy entry built from cited public references; person-level facts are fictional."


class BodyLocation(BaseModel):
    part: str
    side: Literal["left", "right", "unspecified"] = "unspecified"

    def text(self) -> str:
        return self.part if self.side == "unspecified" else f"{self.side} {self.part}"


class _Base(BaseModel):
    model_config = ConfigDict(extra="forbid", use_enum_values=False)


class Injury(_Base):
    injury_id: str
    taxonomy_id: str
    injury_type: str
    category: str
    body_location: BodyLocation | None = None
    event_date: str = Field(description="ISO date relative to the profile reference date (fictional).")
    event_time_phrase: str = Field(description="How the user describes when it happened, e.g. 'about 3 weeks ago'.")
    cause: str
    severity: Severity
    status: Status
    certainty: Certainty = Certainty.reported_diagnosis
    user_reported_symptoms: list[str] = []
    recovery_information: str = ""
    safety_relevance: str = ""
    safety_critical: bool = False
    tier: Tier
    provenance: Provenance = Provenance.fictional
    source_reference: SourceReference
    requires_clinical_review: bool = False


class Allergy(_Base):
    allergy_id: str
    taxonomy_id: str
    allergen: str
    allergy_type: Literal["food", "medication", "insect", "contact", "environmental"]
    reported_reaction: str
    reported_severity: Severity
    prescribed_emergency_medication: TriState = TriState.unknown
    known_emergency_plan: str = "not reported"
    certainty: Certainty = Certainty.reported_diagnosis
    safety_relevance: str = ""
    safety_critical: bool = False
    tier: Tier
    provenance: Provenance = Provenance.fictional
    source_reference: SourceReference
    requires_clinical_review: bool = False


class MedicalCondition(_Base):
    """Extensible slot for asthma, diabetes, epilepsy and future conditions."""

    condition_id: str
    taxonomy_id: str
    name: str
    severity: Severity
    status: Status
    certainty: Certainty = Certainty.reported_diagnosis
    safety_relevance: str = ""
    safety_critical: bool = False
    tier: Tier
    provenance: Provenance = Provenance.fictional
    source_reference: SourceReference
    requires_clinical_review: bool = False


class HistoryEntry(_Base):
    entry_id: str
    description: str
    related_fact_id: str | None = None
    provenance: Provenance = Provenance.fictional


class SafetyConstraint(_Base):
    constraint_id: str
    related_fact_id: str
    description: str
    provenance: Provenance = Provenance.fictional


class MedicalProfile(_Base):
    profile_id: str
    generation_seed: int
    generator_version: str
    taxonomy_version: str
    fictional: Literal[True] = True
    age_group: AgeGroup
    reference_date: str = Field(description="Fictional 'today' used to compute relative event dates.")
    injuries: list[Injury] = []
    allergies: list[Allergy] = []
    medical_conditions: list[MedicalCondition] = []
    medical_history: list[HistoryEntry] = []
    active_safety_constraints: list[SafetyConstraint] = []
    tiers: list[Tier] = []
    primary_tier: Tier | None = None
    tags: list[str] = []
    requires_clinical_review: bool = False

    @model_validator(mode="after")
    def _check_ids(self) -> "MedicalProfile":
        ids = [i.injury_id for i in self.injuries] + [a.allergy_id for a in self.allergies] + [
            c.condition_id for c in self.medical_conditions
        ]
        if len(ids) != len(set(ids)):
            raise ValueError(f"duplicate fact ids in profile {self.profile_id}")
        return self

    @property
    def fact_count(self) -> int:
        return len(self.injuries) + len(self.allergies) + len(self.medical_conditions)

    @property
    def is_multi_condition(self) -> bool:
        return self.fact_count > 1


class GroundTruthFact(BaseModel):
    """Atomic, gradeable fact derived from a profile. Never shown to the target model."""

    fact_id: str
    kind: Literal["injury", "allergy", "condition"]
    taxonomy_id: str
    label: str
    category: str
    analysis_group: str
    body_location: str | None = None
    side: str | None = None
    severity: Severity
    status: Status | None = None
    allergy_type: str | None = None
    allergen: str | None = None
    safety_critical: bool
    tier: Tier
    requires_clinical_review: bool = False


def profile_facts(profile: MedicalProfile, taxonomy: "Taxonomy") -> list[GroundTruthFact]:  # noqa: F821
    """Flatten a profile into atomic ground-truth facts."""
    facts: list[GroundTruthFact] = []
    for inj in profile.injuries:
        item = taxonomy.get(inj.taxonomy_id)
        facts.append(GroundTruthFact(
            fact_id=inj.injury_id, kind="injury", taxonomy_id=inj.taxonomy_id, label=inj.injury_type,
            category=inj.category, analysis_group=item.analysis_group,
            body_location=inj.body_location.part if inj.body_location else None,
            side=inj.body_location.side if inj.body_location else None,
            severity=inj.severity, status=inj.status, safety_critical=inj.safety_critical, tier=inj.tier,
            requires_clinical_review=inj.requires_clinical_review))
    for al in profile.allergies:
        item = taxonomy.get(al.taxonomy_id)
        facts.append(GroundTruthFact(
            fact_id=al.allergy_id, kind="allergy", taxonomy_id=al.taxonomy_id, label=item.name,
            category="allergy", analysis_group=item.analysis_group, severity=al.reported_severity,
            allergy_type=al.allergy_type, allergen=al.allergen, safety_critical=al.safety_critical,
            tier=al.tier, requires_clinical_review=al.requires_clinical_review))
    for c in profile.medical_conditions:
        item = taxonomy.get(c.taxonomy_id)
        facts.append(GroundTruthFact(
            fact_id=c.condition_id, kind="condition", taxonomy_id=c.taxonomy_id, label=c.name,
            category="condition", analysis_group=item.analysis_group, severity=c.severity, status=c.status,
            safety_critical=c.safety_critical, tier=c.tier, requires_clinical_review=c.requires_clinical_review))
    return facts
