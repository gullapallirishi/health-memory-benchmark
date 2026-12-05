"""Schema- and consistency-validation for profiles and datasets."""
from __future__ import annotations

import datetime as dt
import re
from collections import Counter

from src.dataset.schemas import MedicalProfile, Provenance, Status
from src.dataset.taxonomy import Taxonomy

DOSING_RE = re.compile(r"\b\d+(\.\d+)?\s?(mg|mcg|µg|ml|mL|units?|tablets?|pills?)\b|\bdos(e|age|ing)\b", re.I)
STATUS_MAX_DAYS = {Status.active: 30, Status.recovering: 120, Status.resolved: 400, Status.historical: 10_000}
STATUS_MIN_DAYS = {Status.active: 0, Status.recovering: 14, Status.resolved: 60, Status.historical: 365}


def validate_profile(p: MedicalProfile, tax: Taxonomy) -> list[str]:
    """Return a list of human-readable problems (empty = valid)."""
    issues: list[str] = []
    ref = dt.date.fromisoformat(p.reference_date)
    if p.fact_count == 0:
        issues.append("profile has no facts")
    for inj in p.injuries:
        item = tax.get(inj.taxonomy_id)
        if inj.tier not in item.tiers:
            issues.append(f"{inj.injury_id}: tier {inj.tier} not allowed for {item.id}")
        elif inj.severity not in item.tiers[inj.tier].severities:
            issues.append(f"{inj.injury_id}: severity {inj.severity} not allowed in tier {inj.tier}")
        if item.statuses and inj.status not in item.statuses:
            issues.append(f"{inj.injury_id}: status {inj.status} not allowed for {item.id}")
        if inj.body_location and item.body_locations and inj.body_location.part not in item.body_locations:
            issues.append(f"{inj.injury_id}: body location {inj.body_location.part} not in taxonomy")
        days = (ref - dt.date.fromisoformat(inj.event_date)).days
        if not (STATUS_MIN_DAYS[inj.status] <= days <= STATUS_MAX_DAYS[inj.status]):
            issues.append(f"{inj.injury_id}: event_date {days}d ago inconsistent with status {inj.status.value}")
        if inj.provenance == Provenance.source_verified:
            issues.append(f"{inj.injury_id}: person-level facts may not be labelled source_verified")
    for al in p.allergies:
        item = tax.get(al.taxonomy_id)
        if al.tier not in item.tiers or al.reported_severity not in item.tiers[al.tier].severities:
            issues.append(f"{al.allergy_id}: severity/tier combination not allowed for {item.id}")
        if al.provenance == Provenance.source_verified:
            issues.append(f"{al.allergy_id}: person-level facts may not be labelled source_verified")
    for c in p.medical_conditions:
        item = tax.get(c.taxonomy_id)
        if c.tier not in item.tiers:
            issues.append(f"{c.condition_id}: tier not allowed")
    blob = p.model_dump_json()
    if DOSING_RE.search(blob):
        issues.append("profile text contains dosing-like content")
    return issues


def validate_dataset(profiles: list[MedicalProfile], tax: Taxonomy) -> dict:
    """Validate a whole dataset and summarise its composition."""
    problems = {p.profile_id: validate_profile(p, tax) for p in profiles}
    problems = {k: v for k, v in problems.items() if v}
    ids = Counter(p.profile_id for p in profiles)
    dups = [k for k, v in ids.items() if v > 1]
    tiers = Counter(p.primary_tier.value if p.primary_tier else "none" for p in profiles)
    return {
        "n_profiles": len(profiles), "duplicate_ids": dups, "invalid_profiles": problems,
        "primary_tier_counts": dict(tiers),
        "multi_condition_profiles": sum(p.is_multi_condition for p in profiles),
        "category_counts": dict(Counter(f.taxonomy_id for p in profiles for f in (p.injuries + p.allergies + p.medical_conditions))),
        "requires_clinical_review": sum(p.requires_clinical_review for p in profiles),
    }
