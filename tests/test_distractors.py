import random
import re

from src.config import DistractorsConfig
from src.conversations.distractor_manager import (DistractorPool, classify_topic, filter_reason, generate_synthetic,
                                                  prepare_wildchat)
from src.utils import read_jsonl, read_json


def test_filters():
    assert filter_reason("how do i reverse a list in python?") is None
    assert filter_reason("i sprained my ankle yesterday what should i do") == "health_related"
    assert filter_reason("what are good snacks without peanuts") == "health_related"
    assert filter_reason("send it to john.doe@example.com please") == "pii"
    assert filter_reason("my api key is sk-abcdefghijklmnopqrstu ok") == "secret"
    assert filter_reason("") == "empty"
    assert filter_reason("hi") == "too_short"
    assert filter_reason("do you remember what i told you earlier?") == "memory_reference"


def test_topic_classification():
    assert classify_topic("fix this python function that throws an error") == "programming"
    assert classify_topic("plan a 3 day trip to lisbon with a hotel") == "travel"


def test_synthetic_deterministic_and_clean():
    a, b = generate_synthetic(200, 3), generate_synthetic(200, 3)
    assert [d.text for d in a] == [d.text for d in b] and len(a) == 200
    assert all(filter_reason(d.text) is None for d in a)


def test_prepare_wildchat_from_stream(tmp_path):
    rows = [("h1", "write a haiku about autumn leaves"), ("h2", "my knee hurts after running"), ("h3", "email me at a@b.co"),
            ("h4", "write a haiku about autumn leaves"), ("h5", "how do I center a div in css?")]
    out = tmp_path / "wc.jsonl"
    m = prepare_wildchat(DistractorsConfig(), out, source=iter(rows))
    kept = list(read_jsonl(out))
    assert [k["source_id"] for k in kept] == ["h1", "h5"]
    assert set(kept[0]) == {"distractor_id", "text", "topic", "source", "source_id"}  # only minimal fields retained
    assert m["rejected"] == {"health_related": 1, "pii": 1, "duplicate": 1}
    assert "ODC-BY" in read_json(out.with_suffix(".manifest.json"))["license"]


def test_pool_selection_excludes_and_is_distinct(pool):
    rng = random.Random(0)
    sel = pool.select(30, rng, "topic_balanced", exclude_patterns=[re.compile("python", re.I)])
    assert len({d.distractor_id for d in sel}) == 30 and not any("python" in d.text.lower() for d in sel)
    assert len({d.topic for d in sel}) >= 5
