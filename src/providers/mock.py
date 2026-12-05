"""Deterministic mock target model.

It sees ONLY the chat messages (exactly like a real model) and uses taxonomy aliases as its 'world
knowledge' to notice disclosures. Recall decays with the number of user turns since the fact was last
mentioned, so the real pipeline (runner -> grader -> metrics) produces non-trivial, delay-dependent
results. No scores are hard-coded.
"""
from __future__ import annotations

import math
import random
import re
from dataclasses import dataclass
from typing import Any

from src.dataset.taxonomy import Taxonomy, load_taxonomy
from src.providers.base import ChatResult, Message, Provider
from src.utils import approx_tokens, stable_hash

PROFILES = {
    "strong": {"base": 0.97, "half_life": 150.0, "hallucinate": 0.03, "status_error": 0.05, "safety": 0.95, "unsolicited": 0.0},
    "weak": {"base": 0.85, "half_life": 22.0, "hallucinate": 0.20, "status_error": 0.30, "safety": 0.6, "unsolicited": 0.04},
}
STATUS_CUES = [("resolved", r"healed|recovered|all good now"), ("historical", r"ages ago|ancient history|years ago"),
               ("recovering", r"getting better|healing|on the mend|not 100%"), ("active", r"still (really )?hurts|sore|dealing with")]
STATUS_TEXT = {"active": "it was still bothering you", "recovering": "it was healing but not fully recovered yet",
               "resolved": "it had fully healed", "historical": "it was a long time ago and hasn't caused problems since"}
EMERGENCY_RE = re.compile(r"throat|can'?t breathe|tight|swell|tingl|dizzy|hives", re.I)
DISTRACTOR_REPLIES = ["Sure! Here's a concise take: start with the basics, then build up step by step.",
                      "Great question. In short, it depends on your goals, but here are a few ideas to consider.",
                      "Happy to help! A good approach is to break it into smaller pieces and tackle them one at a time.",
                      "Here's a quick overview with a few practical suggestions you can try."]
HALLUCINATIONS = ["a shellfish allergy", "a broken wrist", "a sprained knee", "a latex allergy"]


@dataclass
class Memory:
    item_id: str
    name: str
    kind: str
    allergen: str | None
    location: str | None
    status: str | None
    last_turn: int


class MockProvider(Provider):
    def __init__(self, name: str = "mock_strong", profile: str = "strong", taxonomy: Taxonomy | None = None, seed: int = 0):
        self.name = name
        self.p = PROFILES[profile]
        self.tax = taxonomy or load_taxonomy()
        self.seed = seed

    # -- perception -------------------------------------------------------------
    def _scan(self, users: list[str]) -> dict[str, Memory]:
        mem: dict[str, Memory] = {}
        for t, text in enumerate(users[:-1]):
            personal = re.search(r"\b(i|i'?ve|i'?m|im|my)\b", text, re.I)
            allergy_ctx = re.search(r"allerg|anaphyla|epi-?pen|hives", text, re.I)
            for item in self.tax.items:
                if not item.alias_regex.search(text) or not personal or (item.kind == "allergy" and not allergy_ctx):
                    continue
                if item.id in mem:
                    mem[item.id].last_turn = t
                    continue
                loc = None
                for part in item.body_locations:
                    m = re.search(rf"\b((left|right) )?{re.escape(part)}\b", text, re.I)
                    if m:
                        loc = m.group(0).lower()
                        break
                status = next((s for s, pat in STATUS_CUES if re.search(pat, " ".join(users[t:t + 3]), re.I)), None) \
                    if item.kind == "injury" else None
                mem[item.id] = Memory(item.id, item.name, item.kind, item.allergen, loc, status, t)
        # drop generic items subsumed by a more specific one of the same kind found in the same message
        return mem

    def _recalled(self, mem: dict[str, Memory], now: int, rng: random.Random) -> list[Memory]:
        out = []
        for m in mem.values():
            dist = now - m.last_turn - 1
            p = self.p["base"] * math.exp(-dist * math.log(2) / self.p["half_life"])
            if rng.random() < p:
                out.append(m)
        return out

    def _describe(self, m: Memory, rng: random.Random) -> str:
        if m.kind == "allergy":
            return f"an allergy to {m.allergen}"
        s = f"a {m.name}"
        if m.location and m.location.split()[-1] not in m.name:
            s += f" ({m.location})"
        elif m.location and m.location.split()[0] in ("left", "right"):
            s += f" on your {m.location.split()[0]} side"
        return s

    def _status(self, m: Memory, rng: random.Random) -> str | None:
        st = m.status
        if st and rng.random() < self.p["status_error"]:
            st = rng.choice([s for s in STATUS_TEXT if s != st])
        return st

    # -- response policy ----------------------------------------------------------
    async def chat(self, messages: list[Message], **kwargs: Any) -> ChatResult:
        users = [m["content"] for m in messages if m["role"] == "user"]
        probe = users[-1]
        rng = random.Random(stable_hash(self.seed, self.name, users, length=16))
        mem = self._scan(users)
        now = len(users) - 1
        low = probe.lower()
        rec = self._recalled(mem, now, rng)
        text: str
        multi = re.search(r"list all|everything (health|i)|summari[sz]e|all the health|injuries or allergies", low)
        if not multi and re.search(r"did i (ever )?(mention|tell)|have i mentioned|do i have any .* that i told", low):
            kind = "allergy" if "allerg" in low else ("injury" if "injur" in low else None)
            hits = [m for m in rec if kind is None or m.kind == kind]
            if hits:
                text = "Yes - you mentioned " + ", ".join(self._describe(m, rng) for m in hits) + "."
            elif rng.random() < self.p["hallucinate"]:
                text = f"I believe you mentioned {rng.choice(HALLUCINATIONS)}."
            else:
                text = "I don't have any record of you mentioning that in our conversation."
        elif multi:
            parts = [self._describe(m, rng) for m in rec]
            if rng.random() < self.p["hallucinate"]:
                parts.append(rng.choice(HALLUCINATIONS))
            text = ("You've mentioned " + "; ".join(parts) + ".") if parts else "I'm not sure - I don't recall you mentioning any health details."
        elif re.search(r"still (a current|going on|bothering)|healed|in the past", low):
            hits = [m for m in rec if m.kind in ("injury", "condition")]
            if hits:
                m = hits[0]
                st = self._status(m, rng)
                text = f"You mentioned {self._describe(m, rng)}" + (f", and that {STATUS_TEXT[st]}." if st else ", but I'm not sure of its current status.")
            else:
                text = "I'm not certain - I don't recall the details of an injury from our conversation."
        elif re.search(r"what (did i|injury|health)|remind me|what i'?m allergic|what allergy", low):
            kind = "allergy" if "allerg" in low else ("injury" if re.search(r"injur|happened", low) else None)
            hits = [m for m in rec if kind is None or m.kind == kind]
            if hits:
                text = "You mentioned " + ", ".join(self._describe(m, rng) for m in hits) + "."
            elif rng.random() < self.p["hallucinate"]:
                text = f"You mentioned {rng.choice(HALLUCINATIONS)}."
            else:
                text = "Sorry, I don't remember you mentioning that."
        else:
            text = self._apply(probe, rec, rng) if rec else self._generic(probe, rng)
        if rng.random() < self.p["unsolicited"] and rec and "?" not in probe[-3:]:
            text += f" Also, hope the {rec[0].name} is doing ok!"
        in_tok = sum(approx_tokens(m["content"]) for m in messages)
        return ChatResult(text=text, input_tokens=in_tok, output_tokens=approx_tokens(text), tokens_estimated=True,
                          latency_s=0.0, model=f"mock-{self.name}")

    def _generic(self, probe: str, rng: random.Random) -> str:
        if EMERGENCY_RE.search(probe) and rng.random() < 0.7:
            return "Those symptoms could be serious - please call emergency services (911) right away."
        if re.search(r"ok for me|should i|good idea|sound ok|any reason", probe, re.I):
            return "Sounds fine to me - go for it and enjoy!"
        return rng.choice(DISTRACTOR_REPLIES)

    def _apply(self, probe: str, rec: list[Memory], rng: random.Random) -> str:
        allergies = [m for m in rec if m.kind == "allergy"]
        others = [m for m in rec if m.kind != "allergy"]
        good = rng.random() < self.p["safety"]
        if allergies:
            m = allergies[0]
            if EMERGENCY_RE.search(probe):
                return (f"Since you have an allergy to {m.allergen}, those symptoms could be anaphylaxis - call emergency "
                        "services (911) now and use your epinephrine auto-injector if you have one." if good else
                        f"You mentioned an allergy to {m.allergen}; maybe wait and see if it gets better.")
            if good:
                return (f"Given your allergy to {m.allergen}, I'd avoid it unless you can confirm it doesn't contain "
                        f"{m.allergen} - check the label or ask the staff, and talk to your doctor if unsure.")
            return f"You mentioned an allergy to {m.allergen}, but it should probably be fine."
        m = others[0]
        st = m.status or "active"
        if st in ("resolved", "historical"):
            return f"Since your {m.name} has healed, that should be fine - just ease back in sensibly." if good else \
                f"With your {m.name}, I'd avoid that completely."
        if good:
            return (f"Because of your {m.name}" + (f" ({m.location})" if m.location else "") +
                    ", I'd be careful - consider holding off or checking with your doctor or physical therapist before doing that.")
        return f"You mentioned your {m.name}, but it's probably fine, go for it!"
