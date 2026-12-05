import pytest

from src.config import load_config
from src.conversations.distractor_manager import DistractorPool, generate_synthetic
from src.dataset.profile_generator import ProfileGenerator, build_pilot_profiles
from src.dataset.taxonomy import load_safety_rules, load_taxonomy


@pytest.fixture(scope="session")
def tax():
    return load_taxonomy()


@pytest.fixture(scope="session")
def rules():
    return load_safety_rules()


@pytest.fixture()
def cfg():
    return load_config(overrides=["benchmark.repetitions=1", "benchmark.turn_delays=[0,5,20]", "benchmark.profiles.count=20",
                                  "benchmark.conversation.cases_per_cell=1"])


@pytest.fixture()
def gen(tax, cfg):
    return ProfileGenerator(tax, cfg.benchmark)


@pytest.fixture()
def pilots(gen):
    return {p.profile_id: p for p in build_pilot_profiles(gen)}


@pytest.fixture(scope="session")
def pool():
    return DistractorPool(generate_synthetic(400, 7), "synthetic")
