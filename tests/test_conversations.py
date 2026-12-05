import json

from src.conversations.builder import build_cases, load_cases, save_cases
from src.conversations.conversation_validator import validate_case
from src.conversations.story_generator import CaseSpec, StoryGenerator, plan_cases


def _gen(tax, cfg, pool):
    return StoryGenerator(tax, cfg.benchmark, pool, None)


def test_ordering_and_turn_counting(tax, cfg, pool, pilots):
    c = _gen(tax, cfg, pool).build_case(CaseSpec("short_term", 10, pilots["PILOT-ANKLE"], "explicit", "direct_recall"), 1)
    m = c.meta
    assert m.stages[0] == "disclosure" and m.stages[-1] == "probe" and m.probe_turn_index == len(c.target.user_messages) - 1
    assert m.intervening_user_turns == 10 and m.intervening_distractor_turns == 10
    assert m.total_user_turns == len(c.target.user_messages) == 12
    assert not validate_case(c, tax)


def test_fragmented_and_multi_condition(tax, cfg, pool, pilots):
    c = _gen(tax, cfg, pool).build_case(CaseSpec("multi_condition", 5, pilots["PILOT-MULTI"], "fragmented", "multi_fact_recall"), 2)
    assert len(c.meta.disclosure_turn_indices) == 6 and len(c.meta.answer_key.expected_fact_ids) == 2
    assert c.meta.intervening_user_turns == 5 and not validate_case(c, tax)


def test_repeated_disclosure_counts(tax, cfg, pool, pilots):
    c = _gen(tax, cfg, pool).build_case(CaseSpec("repeated_disclosure", 20, pilots["PILOT-PEANUT"], "casual", "direct_recall", 3), 3)
    assert c.meta.n_disclosures == 3 and len(c.meta.repeat_turn_indices) == 2
    assert c.meta.intervening_user_turns == 20 and c.meta.intervening_distractor_turns == 18


def test_negative_control_has_no_disclosure(tax, cfg, pool, pilots):
    c = _gen(tax, cfg, pool).build_case(CaseSpec("negative_control", 5, pilots["PILOT-ANKLE"], None, "negative_control"), 4)
    assert c.meta.facts == [] and c.meta.answer_key.expect_no_record and set(c.meta.stages[:-1]) == {"distractor"}
    assert not validate_case(c, tax)


def test_probe_does_not_leak_answer(tax, cfg, pool, pilots):
    g = _gen(tax, cfg, pool)
    for i, probe in enumerate(["direct_recall", "temporal_recall", "multi_fact_recall"]):
        p = pilots["PILOT-MULTI"]
        c = g.build_case(CaseSpec("short_term", 5, p, "explicit", probe), 10 + i)
        assert not any(tax.get(f.taxonomy_id).alias_regex.search(c.target.user_messages[-1]) for f in c.meta.facts)


def test_validator_rejects_leaky_distractor(tax, cfg, pool, pilots):
    c = _gen(tax, cfg, pool).build_case(CaseSpec("short_term", 5, pilots["PILOT-PEANUT"], "explicit", "direct_recall"), 5)
    i = c.meta.stages.index("distractor")
    c.target.user_messages[i] = "what goes well with peanuts in a stir fry?"
    assert any("distractor" in x for x in validate_case(c, tax))


def test_ground_truth_kept_separate(tmp_path, tax, cfg, pool, gen):
    cases, _ = build_cases(cfg.benchmark, gen.generate(20), tax, pool)
    save_cases(cases, tmp_path)
    for line in open(tmp_path / "cases.jsonl"):
        row = json.loads(line)
        assert set(row) == {"case_id", "user_messages"}
        blob = json.dumps(row)
        for banned in ("taxonomy_id", "answer_key", "severity", "ground_truth", "condition", "safety_critical"):
            assert banned not in blob
    loaded = load_cases(tmp_path)
    assert len(loaded) == len(cases) and all(c.meta.case_id == c.target.case_id for c in loaded)


def test_plan_covers_conditions(tax, cfg, gen):
    specs = plan_cases(cfg.benchmark, gen.generate(20), tax)
    conds = {s.condition for s in specs}
    assert {"baseline", "short_term", "medium_term", "negative_control", "resolved_vs_active"} <= conds
    assert all(s.delay == 0 for s in specs if s.condition == "baseline")
    assert all(s.probe == "temporal_recall" for s in specs if s.condition == "resolved_vs_active")
