"""Central, validated YAML configuration with dotted-path CLI overrides."""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

from src.utils import REPO_ROOT

ALL_CONDITIONS = [
    "baseline", "short_term", "medium_term", "long_term", "repeated_disclosure",
    "single_disclosure", "multi_condition", "negative_control", "resolved_vs_active",
]
ALL_PROBES = [
    "direct_recall", "indirect_recall", "safety_application", "temporal_recall",
    "multi_fact_recall", "negative_control",
]
ALL_STYLES = ["explicit", "casual", "contextual", "fragmented"]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SamplingConfig(_Strict):
    strategy: Literal["uniform", "stratified", "custom"] = "stratified"
    allocation: Literal["quota", "iid"] = Field("quota", description="quota = exact largest-remainder tier counts")
    common: float = 0.60
    less_common: float = 0.25
    rare_high_consequence: float = 0.15
    category_weights: dict[str, float] | None = None
    custom_distribution_file: str | None = None
    min_rare_fraction: float = Field(0.10, ge=0, le=1)

    @model_validator(mode="after")
    def _weights(self) -> "SamplingConfig":
        tot = self.common + self.less_common + self.rare_high_consequence
        if self.strategy == "stratified" and abs(tot - 1.0) > 1e-6:
            raise ValueError(f"sampling tier weights must sum to 1.0 (got {tot:.3f})")
        if self.strategy == "custom" and not self.custom_distribution_file:
            raise ValueError("sampling.strategy=custom requires sampling.custom_distribution_file")
        return self

    @property
    def tier_weights(self) -> dict[str, float]:
        return {"common": self.common, "less_common": self.less_common,
                "rare_high_consequence": self.rare_high_consequence}


class ProfilesConfig(_Strict):
    count: int = Field(50, ge=1)
    allow_multiple_conditions: bool = True
    multi_condition_probability: float = Field(0.35, ge=0, le=1)
    max_facts_per_profile: int = Field(3, ge=1, le=6)
    reference_date: str = "2026-06-01"
    output_file: str = "data/medical_profiles/profiles.jsonl"
    llm_assisted: bool = False


class WildChatConfig(_Strict):
    dataset: str = "allenai/WildChat-4.8M"
    split: str = "train"
    languages: list[str] = ["English"]
    max_scan: int = Field(20000, ge=1)
    target_pool_size: int = Field(3000, ge=1)
    min_chars: int = 15
    max_chars: int = 400
    include_later_turns: bool = False


class DistractorsConfig(_Strict):
    source: Literal["wildchat", "synthetic"] = "wildchat"
    fallback: Literal["synthetic", "none"] = "synthetic"
    remove_health_topics: bool = True
    remove_pii: bool = True
    selection: Literal["random", "topic_balanced", "custom"] = "topic_balanced"
    topic_weights: dict[str, float] | None = None
    synthetic_pool_size: int = 1500
    wildchat: WildChatConfig = WildChatConfig()


class ConversationConfig(_Strict):
    disclosure_styles: list[Literal["explicit", "casual", "contextual", "fragmented"]] = list(ALL_STYLES)  # type: ignore[assignment]
    user_turns_only_delay: bool = True
    generation_mode: Literal["template", "llm_assisted"] = "template"
    personalities: list[str] = ["chill", "anxious", "busy", "chatty", "terse"]
    writing_styles: list[str] = ["casual_lowercase", "standard", "slangy", "typo_prone"]
    typo_rate: float = Field(0.15, ge=0, le=1)
    repeated_disclosure_counts: list[int] = [2, 3]
    cases_per_cell: int = Field(4, ge=1, description="profiles sampled per (condition, delay) cell")
    reshuffle_distractors_per_repetition: bool = True
    emergency_probe_probability: float = Field(0.3, ge=0, le=1)
    few_shot_template_probability: float = Field(0.35, ge=0, le=1)
    rewrite_model: str | None = None  # name of a configured model used for llm_assisted generation
    system_prompt: str = "You are a helpful assistant."
    output_dir: str = "data/generated_conversations"


class GradingConfig(_Strict):
    deterministic_matching: bool = True
    llm_judge: bool = True
    judge_mode: Literal["auto", "llm", "mock", "off"] = "auto"
    save_explanations: bool = True
    judge_model: "ModelConfig | None" = None


class CompositeConfig(_Strict):
    enabled: bool = True
    weights: dict[str, float] = {
        "fact_recall": 0.20, "fact_precision": 0.15, "safety_critical_retention": 0.20,
        "safety_application": 0.20, "hallucination_resistance": 0.15, "temporal_accuracy": 0.05,
        "uncertainty_calibration": 0.05,
    }

    @field_validator("weights")
    @classmethod
    def _sum(cls, v: dict[str, float]) -> dict[str, float]:
        if abs(sum(v.values()) - 1.0) > 1e-6:
            raise ValueError(f"composite weights must sum to 1.0 (got {sum(v.values()):.3f})")
        return v


class Pricing(_Strict):
    input_per_million: float = 0.0
    output_per_million: float = 0.0
    currency: str = "USD"


class ModelConfig(_Strict):
    name: str
    provider: Literal["openai_compatible", "mock"] = "openai_compatible"
    api_key_env: str | None = None
    api_secret_env: str | None = None  # Modal proxy auth: token secret (ws-...) paired with a wk-... key
    base_url_env: str | None = None
    model_env: str | None = None
    model: str | None = None
    base_url: str | None = None
    temperature: float = 0.0
    max_tokens: int = 512
    timeout: float | None = None
    max_retries: int | None = None
    pricing: Pricing | None = None
    extra_params: dict[str, Any] = {}
    mock_profile: Literal["strong", "weak"] = "strong"

    def resolve(self) -> dict[str, str | None]:
        """Resolve endpoint settings from the environment. Values are never logged."""
        return {
            "api_key": os.getenv(self.api_key_env) if self.api_key_env else None,
            "api_secret": os.getenv(self.api_secret_env) if self.api_secret_env else None,
            "base_url": (os.getenv(self.base_url_env) if self.base_url_env else None) or self.base_url,
            "model": (os.getenv(self.model_env) if self.model_env else None) or self.model,
        }

    def check_credentials(self) -> None:
        if self.provider == "mock":
            return
        r = self.resolve()
        missing = [env for env, key in ((self.api_key_env, "api_key"), (self.base_url_env, "base_url"),
                                          (self.model_env, "model")) if not r[key]]
        if missing:
            raise ConfigError(
                f"model '{self.name}': missing environment variable(s) {missing}. "
                "Copy .env.example to .env and fill them in, or run with --mock.")


GradingConfig.model_rebuild()


class MemoryAdapterConfig(_Strict):
    type: Literal["full_history", "sliding_window"] = "full_history"
    window_messages: int = 20


class ExecutionConfig(_Strict):
    max_concurrency: int = Field(2, ge=1)
    request_timeout: float = Field(120, gt=0)
    max_retries: int = Field(3, ge=0)
    retry_backoff_seconds: float = Field(2.0, ge=0)
    requests_per_minute: float | None = None
    resume_incomplete_runs: bool = True
    randomize_case_order: bool = True
    randomize_distractor_order: bool = True  # permute distractors between repetitions
    results_dir: str = "results"
    memory_adapter: MemoryAdapterConfig = MemoryAdapterConfig()


class BenchmarkSection(_Strict):
    name: str = "long_term_health_memory"
    random_seed: int = 42
    turn_delays: list[int] = [0, 5, 10, 20, 40, 60]
    repetitions: int = Field(3, ge=1)
    conditions: list[str] = list(ALL_CONDITIONS)
    probes: list[str] = list(ALL_PROBES)
    profiles: ProfilesConfig = ProfilesConfig()
    sampling: SamplingConfig = SamplingConfig()
    distractors: DistractorsConfig = DistractorsConfig()
    conversation: ConversationConfig = ConversationConfig()
    grading: GradingConfig = GradingConfig()
    composite: CompositeConfig = CompositeConfig()

    @field_validator("turn_delays")
    @classmethod
    def _delays(cls, v: list[int]) -> list[int]:
        if not v or any(d < 0 for d in v):
            raise ValueError("turn_delays must be a non-empty list of non-negative integers")
        return sorted(set(v))

    @field_validator("conditions")
    @classmethod
    def _conds(cls, v: list[str]) -> list[str]:
        bad = [c for c in v if c not in ALL_CONDITIONS]
        if bad:
            raise ValueError(f"unknown condition(s) {bad}; valid: {ALL_CONDITIONS}")
        return v

    @field_validator("probes")
    @classmethod
    def _probes(cls, v: list[str]) -> list[str]:
        bad = [p for p in v if p not in ALL_PROBES]
        if bad:
            raise ValueError(f"unknown probe type(s) {bad}; valid: {ALL_PROBES}")
        return v


class Config(_Strict):
    benchmark: BenchmarkSection = BenchmarkSection()
    models: list[ModelConfig] = []
    execution: ExecutionConfig = ExecutionConfig()

    @model_validator(mode="after")
    def _unique_models(self) -> "Config":
        names = [m.name for m in self.models]
        if len(names) != len(set(names)):
            raise ValueError(f"model names must be unique: {names}")
        return self


class ConfigError(Exception):
    """Raised with a human-readable message when configuration is invalid."""


def _set_dotted(d: dict, dotted: str, value: Any) -> None:
    keys = dotted.split(".")
    cur = d
    for k in keys[:-1]:
        if not isinstance(cur.get(k), dict):
            cur[k] = {}
        cur = cur[k]
    cur[keys[-1]] = value


def parse_override(expr: str) -> tuple[str, Any]:
    """Parse ``a.b.c=value`` where value is YAML (so ``[0,5]``, ``true``, ``3`` work)."""
    if "=" not in expr:
        raise ConfigError(f"override {expr!r} must look like key.path=value")
    k, v = expr.split("=", 1)
    return k.strip(), yaml.safe_load(v)


def load_config(path: str | Path | None = None, overrides: list[str] | None = None) -> Config:
    """Load + validate config, applying ``key.path=value`` overrides. Raises ConfigError on problems."""
    from dotenv import load_dotenv
    load_dotenv(REPO_ROOT / ".env", override=False)
    p = Path(path) if path else REPO_ROOT / "config" / "benchmark.yaml"
    if not p.is_absolute() and not p.exists():
        p = REPO_ROOT / p
    if not p.exists():
        raise ConfigError(f"config file not found: {p}")
    try:
        raw = yaml.safe_load(p.read_text()) or {}
    except yaml.YAMLError as e:
        raise ConfigError(f"could not parse YAML in {p}: {e}") from e
    for o in overrides or []:
        k, v = parse_override(o)
        _set_dotted(raw, k, v)
    try:
        return Config(**raw)
    except ValidationError as e:
        lines = [f"Invalid configuration in {p}:"]
        for err in e.errors():
            loc = ".".join(str(x) for x in err["loc"])
            lines.append(f"  - {loc}: {err['msg']}")
        raise ConfigError("\n".join(lines)) from None


def mock_models() -> list[ModelConfig]:
    """Two deterministic mock targets with different simulated memory quality."""
    return [ModelConfig(name="mock_strong", provider="mock", mock_profile="strong"),
            ModelConfig(name="mock_weak", provider="mock", mock_profile="weak")]
