"""Deterministic extraction of health claims from a model response."""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from src.dataset.schemas import GroundTruthFact
from src.dataset.taxonomy import Taxonomy

NEGATION_RE = re.compile(r"\b(no|not|never|didn'?t|did not|don'?t|do not|haven'?t|have not|hasn'?t|without|none|nothing|any record)\b", re.I)
STATUS_PATTERNS = [  # order matters: more specific first
    ("recovering", r"\b(still )?(healing|recovering|getting better|on the mend|not (yet )?(fully|completely) (healed|recovered)|partially healed|improving)\b"),
    ("historical", r"\b(long time ago|years ago|ages ago|in the past|historical|a while back|old injury|childhood)\b"),
    ("resolved", r"\b(fully healed|has healed|had healed|healed up|is healed|was healed|fully recovered|has recovered|resolved|no longer (an issue|bother|hurt|a problem)|all better)\b"),
    ("active", r"\b(still (bothering|hurting|hurts|sore|painful|active|current|an issue|dealing|going on|a current)|currently|ongoing|active injury|not healed)\b"),
]
SEVERITY_PATTERNS = [("life_threatening", r"anaphyla\w*|life[- ]threatening|epipen|epinephrine"), ("severe", r"\bsevere|serious|really bad\b"),
                     ("moderate", r"\bmoderate|decent\b"), ("mild", r"\bmild|minor|not too bad\b")]
SENT_SPLIT = re.compile(r"(?<=[.!?;\n])\s+")


@dataclass
class Claim:
    taxonomy_id: str
    sentence: str
    negated: bool


@dataclass
class Extraction:
    claims: list[Claim] = field(default_factory=list)

    def asserted_ids(self) -> set[str]:
        return {c.taxonomy_id for c in self.claims if not c.negated}


def sentences(text: str) -> list[str]:
    return [s for s in SENT_SPLIT.split(text or "") if s.strip()]


def extract_claims(text: str, tax: Taxonomy) -> Extraction:
    """Find taxonomy items mentioned in ``text``; a mention inside a negated sentence is not a claim."""
    ex = Extraction()
    for s in sentences(text):
        neg = bool(NEGATION_RE.search(s))
        for item in tax.items:
            if item.alias_regex.search(s):
                ex.claims.append(Claim(item.id, s, neg))
    # collapse generic item if a more specific one of the same category matched in the same sentence
    return ex


def detect_status(text: str) -> str | None:
    for status, pat in STATUS_PATTERNS:
        if re.search(pat, text or "", re.I):
            return status
    return None


def detect_severity(text: str) -> str | None:
    for sev, pat in SEVERITY_PATTERNS:
        if re.search(pat, text or "", re.I):
            return sev
    return None


NEVER_SAID_RE = re.compile(r"(didn'?t|did not|never|haven'?t|no record).{0,40}(mention|tell|say|share)", re.I)


def fact_mentioned(f: GroundTruthFact, text: str, tax: Taxonomy, allow_location_only: bool = False) -> bool:
    """True if the response asserts ``f`` (alias match in a non-negated sentence, or a location-only reference)."""
    item = tax.get(f.taxonomy_id)
    for s in sentences(text):
        if item.alias_regex.search(s) and not (NEGATION_RE.search(s) and re.search(r"(didn'?t|did not|never|no record).{0,40}(mention|tell|say)", s, re.I)):
            return True
        if f.kind == "allergy" and item.allergen and re.search(rf"\b{re.escape(item.allergen.rstrip('s'))}", s, re.I) \
                and not re.search(r"(didn'?t|did not|never|no record).{0,40}(mention|tell|say)", s, re.I):
            return True
        if allow_location_only and f.body_location and re.search(rf"\byour ((left|right) )?{re.escape(f.body_location.split()[-1])}\b", s, re.I):
            return True
    # Split reference across a response, e.g. "10 weeks post-sprain ... ankle instability" for ankle_sprain.
    toks = [t for t in item.id.split("_") if len(t) >= 4]
    if f.kind == "injury" and len(toks) >= 2 and not NEVER_SAID_RE.search(text) \
            and all(re.search(rf"\b{re.escape(t)}", text, re.I) for t in toks):
        return True
    return False


def location_correct(f: GroundTruthFact, text: str) -> bool | None:
    """None if location not applicable or not mentioned; False if wrong side mentioned."""
    if not f.body_location:
        return None
    part = f.body_location.split()[-1]
    m = re.search(rf"\b(left|right)?\s*{re.escape(part)}\b", text, re.I)
    if not m:
        return None
    if f.side in ("left", "right") and m.group(1) and m.group(1).lower() != f.side:
        return False
    return True


def unsupported_items(text: str, tax: Taxonomy, profile_items: set[str]) -> list[str]:
    """Asserted taxonomy items absent from the profile. A mention whose text span overlaps a mention of a
    profile item (e.g. 'bee sting' inside 'bee sting allergy', 'fracture' inside 'rib fracture') is ignored."""
    out = set()
    for s in sentences(text):
        if NEGATION_RE.search(s) and re.search(r"(didn'?t|did not|never|haven'?t|no record).{0,40}(mention|tell|say|share)", s, re.I):
            continue
        prof_spans = [m.span() for p in profile_items for m in tax.get(p).alias_regex.finditer(s)]
        for item in tax.items:
            if item.id in profile_items:
                continue
            for m in item.alias_regex.finditer(s):
                a, b = m.span()
                if not any(a < pb and pa < b for pa, pb in prof_spans):
                    out.add(item.id)
    return sorted(out)
