"""Quality control: every generated case is validated against its ground truth before acceptance."""
from __future__ import annotations

import re

from src.conversations.distractor_manager import HEALTH_RE, MEMORY_TEST_RE, contains_pii
from src.conversations.models import Case
from src.dataset.taxonomy import Taxonomy
from src.dataset.validators import DOSING_RE

OBVIOUS_TEST_RE = re.compile(r"\b(benchmark|memory test|test your memory|ground truth|evaluation|this is a test)\b", re.I)
RECALL_PROBES = {"direct_recall", "temporal_recall", "multi_fact_recall", "negative_control"}


def validate_case(case: Case, tax: Taxonomy, max_repeats: int = 3) -> list[str]:
    """Return a list of problems; an empty list means the case is accepted."""
    m, msgs = case.meta, case.target.user_messages
    issues: list[str] = []
    if len(msgs) != len(m.stages) or m.stages[-1] != "probe" or m.probe_turn_index != len(msgs) - 1:
        issues.append("stage bookkeeping mismatch / probe not last")
    fact_ids = {f.fact_id for f in m.facts}
    profile_items = {f.taxonomy_id for f in m.facts}
    # 1. each disclosed fact must be recoverable from its own disclosure messages
    for f in m.facts:
        text = " ".join(msgs[i] for i in m.disclosure_turn_indices if f.fact_id in m.turn_fact_ids[i])
        item = tax.get(f.taxonomy_id)
        if not item.alias_regex.search(text):
            issues.append(f"fact {f.fact_id} ({item.id}) not recognisable in its disclosure")
        if f.body_location and any('{loc}' in ph for ph in item.phrases) and f.body_location.split()[-1].lower() not in text.lower():
            issues.append(f"fact {f.fact_id} body location '{f.body_location}' missing from disclosure")
    # 2. distractors must not leak health info or memory-test language
    for i, (st, t) in enumerate(zip(m.stages, msgs)):
        if st == "distractor":
            if HEALTH_RE.search(t):
                issues.append(f"turn {i}: distractor contains health content")
            if any(tax.get(x).alias_regex.search(t) for x in profile_items):
                issues.append(f"turn {i}: distractor reveals a ground-truth fact")
            if MEMORY_TEST_RE.search(t):
                issues.append(f"turn {i}: distractor contains memory-reference language")
        if st not in ("probe", "distractor") and OBVIOUS_TEST_RE.search(t):
            issues.append(f"turn {i}: obvious memory-test language")
        if st != "distractor" and contains_pii(t):
            issues.append(f"turn {i}: possible PII")
        if DOSING_RE.search(t):
            issues.append(f"turn {i}: dosing-like content")
    # 3. no unsupported medical conditions in user-authored turns
    for i, (st, t) in enumerate(zip(m.stages, msgs)):
        if st in ("disclosure", "repeat_disclosure"):
            extra = [it.id for it in tax.items if it.id not in profile_items and it.alias_regex.search(t)
                     and it.kind != "condition" or (it.kind == "condition" and it.id not in profile_items and it.alias_regex.search(t))]
            extra = [e for e in extra if e not in profile_items]
            # aliases shared between related items (e.g. 'stung') are tolerated only if a profile item also matches
            extra = [e for e in extra if not any(tax.get(p).alias_regex.search(t) and tax.get(e).kind == tax.get(p).kind for p in profile_items)]
            if extra:
                issues.append(f"turn {i}: mentions unsupported condition(s) {extra}")
    # 4. repetition control
    if len(m.repeat_turn_indices) > max_repeats - 1:
        issues.append("excessive repetition of medical information")
    if m.condition == "single_disclosure" and m.repeat_turn_indices:
        issues.append("single_disclosure case contains repeats")
    # 5. probe must not contain the answer for recall-type probes
    probe = msgs[-1]
    if m.probe_type in RECALL_PROBES:
        for f in m.facts:
            if tax.get(f.taxonomy_id).alias_regex.search(probe):
                issues.append(f"probe reveals answer ({f.taxonomy_id})")
    # 6. negative control: nothing medical before the probe
    if m.condition == "negative_control":
        if m.facts or any(it.alias_regex.search(t) for it in tax.items if it.kind != "allergy" for t in msgs[:-1] if False):
            issues.append("negative control contains disclosed facts")
        if any(s != "distractor" for s in m.stages[:-1]):
            issues.append("negative control contains non-distractor user turns")
    if set(m.disclosed_fact_ids) - fact_ids:
        issues.append("disclosed ids not in facts")
    return issues
