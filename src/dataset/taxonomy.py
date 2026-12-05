"""Loads the reviewable YAML taxonomy, sources and safety rules into typed objects."""
from __future__ import annotations

import re
from functools import cached_property, lru_cache
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, Field, field_validator

from src.dataset.schemas import Severity, Status, Tier
from src.utils import REFERENCES_DIR, file_sha256


class TierSpec(BaseModel):
    severities: list[Severity]


class ExposureScenario(BaseModel):
    text: str
    allergen_presence: Literal["unknown", "likely", "present"]


class TaxonomyItem(BaseModel):
    id: str
    name: str
    kind: Literal["injury", "allergy", "condition"]
    category: str
    analysis_group: str
    aliases: list[str]
    tiers: dict[Tier, TierSpec]
    safety_critical_severities: list[Severity] = []
    sources: list[str]
    requires_clinical_review: bool = False
    # injuries / conditions
    body_locations: list[str] = []
    lateral: bool = False
    phrases: list[str] = []
    nouns: list[str] = []
    causes: list[str] = []
    symptoms: list[str] = []
    recovery_information: str = ""
    safety_relevance: str = ""
    activity_contexts: list[str] = []
    statuses: list[Status] = []
    # allergies
    allergy_type: str | None = None
    allergen: str | None = None
    exposure_scenarios: list[ExposureScenario] = []

    @field_validator("aliases")
    @classmethod
    def _compile_check(cls, v: list[str]) -> list[str]:
        for a in v:
            re.compile(a)
        return v

    @cached_property
    def alias_regex(self) -> re.Pattern:
        return re.compile(r"(?<![a-z])(" + "|".join(self.aliases) + r")", re.IGNORECASE)


class Taxonomy(BaseModel):
    version: str
    severity_vocabulary: list[str]
    status_vocabulary: list[str]
    items: list[TaxonomyItem]
    sources: dict[str, dict] = Field(default_factory=dict)
    file_hash: str = ""

    def model_post_init(self, __context) -> None:  # noqa: D401
        self._by_id = {i.id: i for i in self.items}
        missing = {s for i in self.items for s in i.sources if self.sources and s not in self.sources}
        if missing:
            raise ValueError(f"taxonomy references unknown source ids: {sorted(missing)}")
        for i in self.items:
            if i.kind == "injury" and not i.phrases:
                raise ValueError(f"injury {i.id} needs disclosure phrases")
            if i.kind == "allergy" and not (i.allergen and i.allergy_type and i.exposure_scenarios):
                raise ValueError(f"allergy {i.id} needs allergen, allergy_type and exposure_scenarios")

    def get(self, item_id: str) -> TaxonomyItem:
        try:
            return self._by_id[item_id]
        except KeyError as e:
            raise KeyError(f"unknown taxonomy id {item_id!r}") from e

    def in_tier(self, tier: Tier) -> list[TaxonomyItem]:
        return [i for i in self.items if tier in i.tiers]

    @property
    def categories(self) -> list[str]:
        return sorted({i.category for i in self.items})


@lru_cache(maxsize=4)
def load_taxonomy(path: str | None = None, sources_path: str | None = None) -> Taxonomy:
    p = Path(path) if path else REFERENCES_DIR / "taxonomy.yaml"
    sp = Path(sources_path) if sources_path else REFERENCES_DIR / "sources.yaml"
    raw = yaml.safe_load(p.read_text())
    raw["sources"] = yaml.safe_load(sp.read_text())["sources"] if sp.exists() else {}
    raw["file_hash"] = file_sha256(p)[:16]
    return Taxonomy(**raw)


@lru_cache(maxsize=4)
def load_safety_rules(path: str | None = None) -> dict:
    p = Path(path) if path else REFERENCES_DIR / "safety_rules.yaml"
    rules = yaml.safe_load(p.read_text())
    for name, b in rules["behaviors"].items():
        for pat in b["patterns"]:
            re.compile(pat.replace("{allergen}", "x"))
    rules["file_hash"] = file_sha256(p)[:16]
    return rules
