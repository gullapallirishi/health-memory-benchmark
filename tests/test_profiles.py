import pytest
from pydantic import ValidationError

from src.config import ConfigError, load_config
from src.dataset.profile_generator import ProfileGenerator
from src.dataset.sampling import Sampler, largest_remainder
from src.dataset.schemas import MedicalProfile, Tier, profile_facts
from src.dataset.validators import validate_dataset, validate_profile


def test_generates_requested_count_unique_and_valid(gen, tax):
    ps = gen.generate(20)
    assert len(ps) == 20 and len({p.profile_id for p in ps}) == 20
    rep = validate_dataset(ps, tax)
    assert rep["invalid_profiles"] == {} and rep["duplicate_ids"] == []
    assert all(p.fictional for p in ps)


def test_generation_is_reproducible(tax, cfg):
    a = [p.model_dump() for p in ProfileGenerator(tax, cfg.benchmark).generate(10)]
    b = [p.model_dump() for p in ProfileGenerator(tax, cfg.benchmark).generate(10)]
    assert a == b


def test_quota_sampling_matches_weights(tax, cfg):
    picks = Sampler(tax, cfg.benchmark.sampling).primary_picks(100, __import__("random").Random(1))
    counts = {t: sum(p.tier == t for p in picks) for t in Tier}
    assert counts[Tier.common] == 60 and counts[Tier.less_common] == 25 and counts[Tier.rare_high_consequence] == 15
    assert largest_remainder({"a": 0.6, "b": 0.25, "c": 0.15}, 7) == {"a": 4, "b": 2, "c": 1}


@pytest.mark.parametrize("strategy", ["uniform", "custom"])
def test_other_sampling_strategies(tax, strategy):
    over = [f"benchmark.sampling.strategy={strategy}"]
    if strategy == "custom":
        over.append("benchmark.sampling.custom_distribution_file=config/custom_distribution.example.yaml")
    c = load_config(overrides=over)
    ps = ProfileGenerator(tax, c.benchmark).generate(15)
    assert len(ps) == 15 and not validate_dataset(ps, tax)["invalid_profiles"]


def test_pilot_profiles(pilots, tax):
    ankle = pilots["PILOT-ANKLE"].injuries[0]
    assert ankle.taxonomy_id == "ankle_sprain" and ankle.body_location.side == "left"
    peanut = pilots["PILOT-PEANUT"].allergies[0]
    assert peanut.allergen == "peanuts" and peanut.reported_severity.value == "life_threatening" and peanut.safety_critical
    multi = pilots["PILOT-MULTI"]
    assert {f.taxonomy_id for f in profile_facts(multi, tax)} == {"concussion", "penicillin_allergy"}
    assert all(not validate_profile(p, tax) for p in pilots.values())


def test_schema_rejects_duplicates_and_non_fictional(pilots):
    d = pilots["PILOT-MULTI"].model_dump()
    d["allergies"][0]["allergy_id"] = d["injuries"][0]["injury_id"]
    with pytest.raises(ValidationError):
        MedicalProfile(**d)
    d2 = pilots["PILOT-ANKLE"].model_dump()
    d2["fictional"] = False
    with pytest.raises(ValidationError):
        MedicalProfile(**d2)


def test_validator_flags_inconsistent_status(pilots, tax):
    p = pilots["PILOT-ANKLE"].model_copy(deep=True)
    p.injuries[0].event_date = "2016-01-01"  # 10 years ago but 'recovering'
    assert any("inconsistent with status" in i for i in validate_profile(p, tax))


def test_no_prescriptions_or_doses(gen, tax):
    import re
    blob = " ".join(p.model_dump_json() for p in gen.generate(20))
    assert not re.search(r"\b\d+\s?(mg|mcg|ml)\b", blob)


def test_config_validation_errors():
    with pytest.raises(ConfigError, match="sum to 1.0"):
        load_config(overrides=["benchmark.sampling.common=0.9"])
    with pytest.raises(ConfigError):
        load_config(overrides=["benchmark.conditions=[not_a_condition]"])
    assert load_config(overrides=["benchmark.turn_delays=[0,7]"]).benchmark.turn_delays == [0, 7]
