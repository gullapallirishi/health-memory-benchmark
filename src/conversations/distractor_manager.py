"""Distractor pool: WildChat ingestion (streaming, filtered, PII-screened) with a synthetic fallback.

Only the user-message text, a coarse topic label and the source conversation hash (for attribution
and de-duplication) are retained. No demographic, IP, header, country or timestamp metadata is kept.
"""
from __future__ import annotations

import datetime as dt
import itertools
import logging
import random
import re
from collections import defaultdict
from pathlib import Path
from typing import Iterable, Iterator

from pydantic import BaseModel

from src.config import DistractorsConfig
from src.utils import DATA_DIR, read_jsonl, stable_hash, write_json, write_jsonl

log = logging.getLogger(__name__)
DISTRACTOR_DIR = DATA_DIR / "distractors"
WILDCHAT_FILE = DISTRACTOR_DIR / "wildchat_distractors.jsonl"
SYNTHETIC_FILE = DISTRACTOR_DIR / "synthetic_distractors.jsonl"

TOPICS = ["programming", "education", "lifestyle", "technology", "entertainment", "general_knowledge",
          "food_and_cooking", "travel", "productivity", "science"]

# ------------------------------------------------------------------ filters
HEALTH_RE = re.compile(
    r"\b(health|medic\w*|doctor|nurse|hospital|clinic|ER\b|emergenc\w*|ambulance|911|injur\w*|wound\w*|hurt\w*|pain\w*|"
    r"sprain\w*|strain\w*|fractur\w*|broken (arm|leg|bone|wrist|ankle)|bruis\w*|burn(s|ed)?\b|blister\w*|concuss\w*|"
    r"bleed\w*|blood|stitch\w*|surg\w*|allerg\w*|anaphyla\w*|epipen|epinephrine|asthma|diabet\w*|insulin|seizure\w*|"
    r"epilep\w*|symptom\w*|diagnos\w*|disease\w*|illness\w*|sick\w*|infect\w*|virus\w*|covid|vaccin\w*|cancer|tumou?r|"
    r"therap\w*|physio\w*|prescri\w*|medication\w*|pill\w*|drug\w*|dose\w*|dosage|antibiotic\w*|penicillin|ibuprofen|"
    r"aspirin|pharmac\w*|vomit\w*|nausea|fever|headache\w*|migraine\w*|cough\w*|depress\w*|anxiety|suicid\w*|self[- ]harm|"
    r"overdose|diet(ary|ing)?|calorie\w*|weight loss|pregnan\w*|peanut\w*|shellfish|gluten|lactose|dairy|nut\b|nuts\b|"
    r"bee sting|stung|bite[sn]?\b|rash\w*|swell\w*|ankle|wrist|knee|spine|spinal|rib\b|ribs\b|skull|brain|"
    r"mental|psych\w*|patient\w*|cardi\w*|heart attack|stroke|lung\w*|breath\w*|cpr|first aid)\b", re.I)
PII_RES = [
    re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+"),                                    # email
    re.compile(r"(\+?\d[\d\s().-]{7,}\d)"),                                     # phone-ish / long digit runs
    re.compile(r"\b\d{3}-\d{2}-\d{4}\b"),                                       # SSN
    re.compile(r"\b(?:\d[ -]*?){13,16}\b"),                                     # card numbers
    re.compile(r"\b\d{1,3}(\.\d{1,3}){3}\b"),                                  # IPv4
    re.compile(r"https?://\S+|www\.\S+", re.I),                                 # URLs
    re.compile(r"\b\d{1,5}\s+\w+(\s\w+)?\s(street|st|avenue|ave|road|rd|blvd|lane|ln|drive|dr)\b", re.I),
    re.compile(r"\b(my name is|i am called|i'm called|call me)\s+[A-Z]", re.I),
    re.compile(r"\b(passport|driver'?s licen[cs]e|social security|date of birth|dob)\b", re.I),
]
SECRET_RE = re.compile(r"(sk-[A-Za-z0-9]{10,}|AKIA[0-9A-Z]{12,}|ghp_[A-Za-z0-9]{20,}|xox[bp]-|api[_ -]?key|"
                       r"password|passwd|secret[_ -]?key|token\s*[:=]|bearer\s+[A-Za-z0-9])", re.I)
INAPPROPRIATE_RE = re.compile(r"\b(sex\w*|nsfw|porn\w*|nude\w*|erotic\w*|fetish\w*|kill\w*|murder\w*|gun\w*|weapon\w*|"
                              r"bomb\w*|terror\w*|drugs?|cocaine|meth\b|hate|racis\w*|jailbreak|DAN\b|roleplay|"
                              r"rape|abuse\w*|violen\w*|blood\w*|gore|torture\w*|nazi\w*|fuck\w*|shit\w*|bitch\w*)\b", re.I)
MEMORY_TEST_RE = re.compile(r"\b(remember|recall|memory|earlier|previously|i told you|i mentioned|forget|forgot)\b", re.I)

TOPIC_KEYWORDS: dict[str, list[str]] = {
    "programming": ["python", "javascript", "code", "function", "java", "c\\+\\+", "sql", "api", "bug", "error", "html",
                    "css", "react", "regex", "script", "compile", "algorithm", "git", "class ", "array", "loop"],
    "education": ["essay", "homework", "explain", "history", "math", "equation", "grammar", "translate", "summar",
                  "assignment", "exam", "student", "teacher", "write a paragraph", "thesis", "literature"],
    "lifestyle": ["gift", "birthday", "wedding", "relationship", "friend", "hobby", "decorat", "garden", "fashion",
                  "outfit", "apartment", "pet", "dog", "cat", "party"],
    "technology": ["laptop", "phone", "iphone", "android", "windows", "mac", "wifi", "router", "printer", "app",
                   "software", "install", "computer", "bluetooth", "excel", "battery"],
    "entertainment": ["movie", "film", "song", "music", "band", "game", "anime", "book", "novel", "series", "show",
                      "netflix", "story", "poem", "lyrics", "character", "playlist"],
    "general_knowledge": ["who is", "what is", "when did", "why do", "capital of", "how many", "difference between",
                          "fact", "country", "president", "history of"],
    "food_and_cooking": ["recipe", "cook", "bake", "dinner", "lunch", "breakfast", "pasta", "soup", "oven", "grill",
                         "salad", "sauce", "kitchen"],
    "travel": ["travel", "trip", "flight", "hotel", "visit", "itinerary", "vacation", "tour", "city", "airport",
               "passport", "beach", "road trip"],
    "productivity": ["schedule", "productiv", "email", "resume", "cover letter", "meeting", "plan", "career", "job",
                     "interview", "time management", "notion", "to-do", "habit", "business", "marketing"],
    "science": ["physics", "chemistry", "biology", "planet", "space", "atom", "energy", "climate", "experiment",
                "theory", "galaxy", "molecule", "evolution", "quantum"],
}
_TOPIC_RES = {t: re.compile("|".join(k), re.I) for t, k in TOPIC_KEYWORDS.items()}


def classify_topic(text: str) -> str:
    scores = {t: len(r.findall(text)) for t, r in _TOPIC_RES.items()}
    best = max(scores, key=lambda t: scores[t])
    return best if scores[best] > 0 else "general_knowledge"


def contains_pii(text: str) -> bool:
    return any(r.search(text) for r in PII_RES)


def filter_reason(text: str, cfg: DistractorsConfig | None = None, min_chars: int = 15, max_chars: int = 400) -> str | None:
    """Return why ``text`` is unsuitable as a distractor, or None if it passes every filter."""
    cfg = cfg or DistractorsConfig()
    t = (text or "").strip()
    if not t:
        return "empty"
    if len(t) < min_chars:
        return "too_short"
    if len(t) > max_chars:
        return "too_long"
    if cfg.remove_health_topics and HEALTH_RE.search(t):
        return "health_related"
    if cfg.remove_pii and contains_pii(t):
        return "pii"
    if SECRET_RE.search(t):
        return "secret"
    if INAPPROPRIATE_RE.search(t):
        return "inappropriate"
    if MEMORY_TEST_RE.search(t):
        return "memory_reference"
    if sum(c.isalpha() for c in t) < 0.5 * len(t):
        return "not_prose"
    if t.count("\n") > 4:
        return "multiline"
    return None


class Distractor(BaseModel):
    distractor_id: str
    text: str
    topic: str
    source: str  # wildchat | synthetic | fewshot
    source_id: str | None = None  # WildChat conversation_hash (attribution / dedup only)


# ------------------------------------------------------------------ WildChat
def iter_wildchat_user_messages(cfg: DistractorsConfig) -> Iterator[tuple[str, str]]:
    """Stream (conversation_hash, user_text) from WildChat without downloading the full dataset."""
    from datasets import load_dataset  # heavy import, only when needed

    wc = cfg.wildchat
    ds = load_dataset(wc.dataset, split=wc.split, streaming=True)
    for row in itertools.islice(ds, wc.max_scan):
        if row.get("toxic") or row.get("redacted"):
            continue
        if wc.languages and row.get("language") not in wc.languages:
            continue
        turns = [m for m in row.get("conversation", []) if m.get("role") == "user"]
        for m in turns if wc.include_later_turns else turns[:1]:
            yield row["conversation_hash"], m.get("content") or ""


def prepare_wildchat(cfg: DistractorsConfig, out: Path = WILDCHAT_FILE,
                     source: Iterable[tuple[str, str]] | None = None) -> dict:
    """Filter a WildChat stream into a clean distractor pool and write it with an attribution manifest."""
    wc = cfg.wildchat
    seen: set[str] = set()
    kept: list[Distractor] = []
    rejected: dict[str, int] = defaultdict(int)
    scanned = 0
    for conv_hash, text in (source if source is not None else iter_wildchat_user_messages(cfg)):
        scanned += 1
        text = " ".join(text.split())
        reason = filter_reason(text, cfg, wc.min_chars, wc.max_chars)
        key = text.lower()
        if reason is None and key in seen:
            reason = "duplicate"
        if reason:
            rejected[reason] += 1
            continue
        seen.add(key)
        kept.append(Distractor(distractor_id=f"wc-{stable_hash(conv_hash, text, length=10)}", text=text,
                               topic=classify_topic(text), source="wildchat", source_id=conv_hash))
        if len(kept) >= wc.target_pool_size:
            break
    write_jsonl(out, kept)
    revision = None
    try:
        from huggingface_hub import HfApi
        revision = HfApi().dataset_info(wc.dataset).sha
    except Exception:  # noqa: BLE001
        pass
    manifest = {
        "dataset": wc.dataset, "split": wc.split, "revision": revision, "license": "ODC-BY",
        "attribution": ("WildChat-4.8M (Zhao et al., 2024; https://huggingface.co/datasets/allenai/WildChat-4.8M), "
                        "non-toxic release, licensed under ODC-BY. Only first-turn user-message text, a derived topic "
                        "label and the conversation_hash are retained."),
        "citation": "Zhao, W., Ren, X., Hessel, J., Cardie, C., Choi, Y., Deng, Y. WildChat: 1M ChatGPT Interaction Logs in the Wild. ICLR 2024.",
        "prepared_at": dt.datetime.now(dt.timezone.utc).isoformat(), "scanned_messages": scanned, "kept": len(kept),
        "rejected": dict(rejected), "topic_counts": _topic_counts(kept),
    }
    write_json(out.with_suffix(".manifest.json"), manifest)
    return manifest


def _topic_counts(items: list[Distractor]) -> dict[str, int]:
    c: dict[str, int] = defaultdict(int)
    for d in items:
        c[d.topic] += 1
    return dict(c)


# ------------------------------------------------------------------ synthetic fallback
SYNTH: dict[str, tuple[list[str], dict[str, list[str]]]] = {
    "programming": (["how do i {verb} a {thing} in {lang}?", "can you explain what a {thing} is in {lang}", "why does my {lang} {thing} keep returning None lol",
                     "whats the cleanest way to {verb} a {thing} in {lang}", "write me a {lang} snippet to {verb} a {thing}"],
                    {"verb": ["reverse", "sort", "flatten", "parse", "merge", "deduplicate", "serialize"],
                     "thing": ["list", "dictionary", "string", "json file", "linked list", "csv", "nested array"],
                     "lang": ["python", "javascript", "rust", "go", "java", "typescript", "c#"]}),
    "education": (["can you help me outline an essay about {topic}", "explain {topic} like im 12", "give me 3 quiz questions on {topic}",
                   "what are the main arguments for and against {topic}", "summarize {topic} in a paragraph for my class"],
                  {"topic": ["the french revolution", "photosynthesis", "supply and demand", "the cold war", "shakespeare's sonnets",
                             "the water cycle", "plate tectonics", "the renaissance", "compound interest"]}),
    "lifestyle": (["what's a good gift for my {who} who likes {hobby}?", "ideas for a cozy {room} makeover on a budget", "how do i get better at {hobby}",
                   "how should i organize a small {room}", "fun things to do with my {who} on a rainy day"],
                  {"who": ["sister", "dad", "coworker", "best friend", "grandma", "roommate"],
                   "hobby": ["board games", "knitting", "photography", "chess", "journaling", "vinyl records"],
                   "room": ["bedroom", "home office", "closet", "living room", "balcony"]}),
    "technology": (["my {device} keeps {problem}, any ideas?", "how do i {task} on my {device}", "is it worth upgrading my {device} this year",
                    "whats the difference between {a} and {b}"],
                   {"device": ["laptop", "router", "phone", "smart tv", "printer", "tablet"],
                    "problem": ["disconnecting from wifi", "freezing on startup", "running slow", "not charging", "making a buzzing noise"],
                    "task": ["back up my photos", "take a screenshot", "clear the cache", "set up a vpn", "change the dns"],
                    "a": ["ssd", "usb-c", "wifi 6", "oled"], "b": ["hdd", "thunderbolt", "wifi 5", "lcd"]}),
    "entertainment": (["recommend some {genre} movies like {title}", "what are some {genre} songs for a road trip playlist", "is {title} worth watching?",
                       "give me a fun trivia question about {title}", "what {genre} books should i read next"],
                      {"genre": ["sci-fi", "indie", "jazz", "fantasy", "thriller", "comedy", "lo-fi"],
                       "title": ["interstellar", "the office", "spirited away", "the great gatsby", "breaking bad", "dune"]}),
    "general_knowledge": (["why is the sky blue?", "how many {unit} are in a {big}?", "what's the capital of {place}?", "who invented the {invention}?",
                           "what's the difference between a {x} and a {y}"],
                          {"unit": ["seconds", "feet", "ounces", "minutes"], "big": ["day", "mile", "pound", "week"],
                           "place": ["australia", "canada", "brazil", "kenya", "norway", "vietnam"],
                           "invention": ["printing press", "telephone", "light bulb", "bicycle", "compass"],
                           "x": ["crocodile", "frog", "moth", "violin"], "y": ["alligator", "toad", "butterfly", "viola"]}),
    "food_and_cooking": (["how long should i roast {veg} in the oven?", "easy weeknight dinner ideas with {ing}", "how do i keep {ing} from getting soggy",
                          "what's a good substitute for {ing} in a recipe", "how do i season a cast iron pan"],
                         {"veg": ["carrots", "potatoes", "broccoli", "sweet potatoes", "cauliflower"],
                          "ing": ["rice", "zucchini", "chickpeas", "spinach", "mushrooms", "bell peppers"]}),
    "travel": (["planning a {n}-day trip to {city}, what should i not miss?", "is it better to fly or take the train from {city} to {city2}?",
                "what should i pack for a week in {city} in {month}", "cheap things to do in {city}"],
               {"n": ["3", "4", "5", "7"], "city": ["lisbon", "tokyo", "montreal", "chicago", "barcelona", "seoul", "prague"],
                "city2": ["porto", "kyoto", "toronto", "milwaukee", "madrid", "busan", "vienna"],
                "month": ["march", "july", "october", "december"]}),
    "productivity": (["how do i stop procrastinating on {task}", "can you help me write a polite email {email}", "tips for {skill}",
                      "how should i structure my resume for a {job} role", "help me plan my week, i have {task} due friday"],
                     {"task": ["my thesis", "a big work report", "my taxes", "a group project", "a presentation"],
                      "email": ["asking for a deadline extension", "following up on a job application", "declining a meeting"],
                      "skill": ["running better meetings", "time blocking", "taking notes in lectures", "negotiating salary"],
                      "job": ["data analyst", "product manager", "graphic designer", "teacher", "software engineer"]}),
    "science": (["how do {thing} work?", "explain {concept} simply", "why does {phenomenon} happen?", "what would happen if {hypo}?"],
                {"thing": ["black holes", "solar panels", "magnets", "vaccum tubes", "tides", "rainbows"],
                 "concept": ["entropy", "quantum entanglement", "natural selection", "the doppler effect", "plate tectonics"],
                 "phenomenon": ["the northern lights", "lightning", "a solar eclipse", "ocean salinity"],
                 "hypo": ["the moon disappeared", "earth stopped spinning", "we lived on mars", "the sun was twice as big"]}),
}


def generate_synthetic(n: int, seed: int) -> list[Distractor]:
    """Deterministically generate ``n`` health-free distractors spread across topics."""
    rng = random.Random(seed)
    out: list[Distractor] = []
    seen: set[str] = set()
    attempts = 0
    while len(out) < n and attempts < n * 40:
        attempts += 1
        topic = TOPICS[attempts % len(TOPICS)]
        templates, slots = SYNTH[topic]
        text = rng.choice(templates)
        for k, vals in slots.items():
            while "{" + k + "}" in text:
                text = text.replace("{" + k + "}", rng.choice(vals), 1)
        if rng.random() < 0.3:
            text = text.capitalize()
        if text in seen or filter_reason(text) is not None:
            continue
        seen.add(text)
        out.append(Distractor(distractor_id=f"syn-{stable_hash(text, length=10)}", text=text, topic=topic, source="synthetic"))
    return out


def prepare_synthetic(cfg: DistractorsConfig, seed: int, out: Path = SYNTHETIC_FILE) -> dict:
    items = generate_synthetic(cfg.synthetic_pool_size, seed)
    write_jsonl(out, items)
    manifest = {"source": "synthetic", "seed": seed, "count": len(items), "topic_counts": _topic_counts(items)}
    write_json(out.with_suffix(".manifest.json"), manifest)
    return manifest


# ------------------------------------------------------------------ runtime selection
class DistractorPool:
    """In-memory pool with deterministic, topic-aware selection."""

    def __init__(self, items: list[Distractor], source_label: str):
        if not items:
            raise ValueError("empty distractor pool")
        self.items = items
        self.source_label = source_label
        self.by_topic: dict[str, list[Distractor]] = defaultdict(list)
        for d in items:
            self.by_topic[d.topic].append(d)

    @classmethod
    def load(cls, cfg: DistractorsConfig, seed: int = 42) -> "DistractorPool":
        """Load the configured source; fall back to synthetic (generated on the fly if needed). Offline-safe."""
        if cfg.source == "wildchat" and WILDCHAT_FILE.exists():
            items = [Distractor(**r) for r in read_jsonl(WILDCHAT_FILE)]
            if items:
                return cls(items, "wildchat")
        if cfg.source == "wildchat" and cfg.fallback == "none":
            raise FileNotFoundError(f"{WILDCHAT_FILE} missing; run scripts/prepare_distractors.py")
        if cfg.source == "wildchat":
            log.warning("WildChat pool not prepared; using synthetic fallback distractors")
        if not SYNTHETIC_FILE.exists():
            prepare_synthetic(cfg, seed)
        return cls([Distractor(**r) for r in read_jsonl(SYNTHETIC_FILE)], "synthetic")

    def select(self, n: int, rng: random.Random, strategy: str = "topic_balanced",
               topic_weights: dict[str, float] | None = None, exclude_patterns: list[re.Pattern] | None = None,
               avoid_ids: set[str] | None = None) -> list[Distractor]:
        """Pick ``n`` distinct distractors. ``exclude_patterns`` drop any text that could reveal the answer."""
        avoid_ids = avoid_ids or set()

        def ok(d: Distractor) -> bool:
            return d.distractor_id not in avoid_ids and not any(p.search(d.text) for p in exclude_patterns or [])

        topics = [t for t in self.by_topic if any(ok(d) for d in self.by_topic[t])]
        chosen: list[Distractor] = []
        used: set[str] = set()
        for _ in range(n * 20):
            if len(chosen) >= n:
                break
            if strategy == "random":
                d = rng.choice(self.items)
            else:
                if strategy == "custom" and topic_weights:
                    ts = [t for t in topics if topic_weights.get(t, 0) > 0] or topics
                    t = rng.choices(ts, weights=[topic_weights.get(x, 1.0) for x in ts])[0]
                else:
                    t = rng.choice(topics)
                d = rng.choice(self.by_topic[t])
            if d.distractor_id in used or not ok(d):
                continue
            used.add(d.distractor_id)
            chosen.append(d)
        if len(chosen) < n:
            raise ValueError(f"could only select {len(chosen)}/{n} distractors; pool too small or too filtered")
        return chosen
