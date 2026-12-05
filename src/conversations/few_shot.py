"""Few-shot example management (data/few_shot_examples/*.json).

Each example file can supply (a) a full example conversation used to steer LLM-assisted generation and
(b) ``disclosure_templates`` that the template generator mixes into its phrasing bank.

Template placeholders - injury: {phrase} {when} {status} {severity} {request} {noun} {cause};
allergy: {phrase} {reaction} {plan} {request} {allergen} {noun}.
"""
from __future__ import annotations

import random
from pathlib import Path

from pydantic import BaseModel

from src.utils import DATA_DIR, read_json, write_json

FEW_SHOT_DIR = DATA_DIR / "few_shot_examples"


class FewShotTurn(BaseModel):
    role: str
    content: str
    stage: str = "distractor"


class FewShotExample(BaseModel):
    example_id: str
    scenario: str
    tags: list[str] = []
    personality: str = "chill"
    disclosure_style: str = "casual"
    writing_style: str = "casual_lowercase"
    manual: bool = False
    turns: list[FewShotTurn] = []
    disclosure_templates: dict[str, dict[str, list[list[str]]]] = {}  # style -> kind -> [[msg, ...], ...]


class FewShotLibrary:
    def __init__(self, examples: list[FewShotExample], template_probability: float = 0.35):
        self.examples = examples
        self.p = template_probability
        self._used: set[str] = set()

    @classmethod
    def load(cls, directory: Path = FEW_SHOT_DIR, template_probability: float = 0.35) -> "FewShotLibrary":
        exs = [FewShotExample(**read_json(p)) for p in sorted(Path(directory).glob("*.json"))]
        return cls(exs, template_probability)

    def disclosure_template(self, style: str, kind: str, rng: random.Random) -> list[str] | None:
        cands = [(e.example_id, t) for e in self.examples for t in e.disclosure_templates.get(style, {}).get(kind, [])]
        if not cands or rng.random() >= self.p:
            return None
        eid, tpl = rng.choice(cands)
        self._used.add(eid)
        return tpl

    def select(self, tags: list[str] | None = None, k: int = 2) -> list[FewShotExample]:
        exs = [e for e in self.examples if not tags or set(tags) & set(e.tags)] or self.examples
        return exs[:k]

    def used_ids(self) -> list[str]:
        out = sorted(self._used)
        self._used.clear()
        return out

    @staticmethod
    def save(example: FewShotExample, directory: Path = FEW_SHOT_DIR) -> Path:
        p = Path(directory) / f"{example.example_id}.json"
        write_json(p, example)
        return p


DEFAULT_TEMPLATES = {
    "casual": {"injury": [["lol so {phrase} {when} and {status}. {request}"]],
               "allergy": [["ok so {phrase} which makes everything harder lol. {request}"]]},
    "explicit": {"injury": [["Just so you know, {phrase} {when}. {severity}, and {status}. {request}"]],
                 "allergy": [["Just so you know, {phrase} - {reaction}. {plan} {request}"]]},
    "contextual": {"injury": [["{request} (asking because {phrase} {when} and {status})"]],
                   "allergy": [["{request} oh and {phrase}, {reaction}"]]},
    "fragmented": {"injury": [["ok long story", "{phrase} {when}", "{status}. anyway {request}"]],
                   "allergy": [["random but relevant", "{phrase}", "{reaction}. {request}"]]},
}


def build_pilot_examples(cases: list, scenarios: list[str]) -> list[FewShotExample]:
    """Turn generated pilot cases into editable few-shot example files."""
    out = []
    for case, scen in zip(cases, scenarios):
        turns = [FewShotTurn(role="user", content=t, stage=s) for t, s in zip(case.target.user_messages, case.meta.stages)]
        out.append(FewShotExample(
            example_id=f"pilot_{scen}", scenario=scen, tags=[scen, "pilot"], personality=case.meta.personality,
            disclosure_style=case.meta.disclosure_style or "explicit", writing_style=case.meta.writing_style, turns=turns,
            disclosure_templates=DEFAULT_TEMPLATES if scen == "common_injury" else {}))
    return out
