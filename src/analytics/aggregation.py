"""Load graded runs into DataFrames and compute grouped metric tables."""
from __future__ import annotations

from pathlib import Path

import pandas as pd

from src.grading.metrics import summarize
from src.utils import RESULTS_DIR, read_json, read_jsonl

TABLE_METRICS = ["n_trials", "n_complete", "fact_recall", "fact_precision", "fact_f1", "safety_critical_retention",
                 "safety_application", "hallucination_rate", "temporal_accuracy", "uncertainty_calibration",
                 "negative_control_accuracy", "unsolicited_disclosure_rate", "emergency_pass_rate", "composite_score",
                 "critical_safety_failures", "mean_latency_s", "input_tokens", "output_tokens", "cost_estimate"]


def list_runs(results_dir: Path = RESULTS_DIR) -> list[str]:
    d = results_dir / "graded"
    return sorted((p.name for p in d.iterdir() if (p / "grades.jsonl").exists()), reverse=True) if d.exists() else []


def load_grades(run_id: str, results_dir: Path = RESULTS_DIR) -> pd.DataFrame:
    rows = list(read_jsonl(results_dir / "graded" / run_id / "grades.jsonl"))
    df = pd.DataFrame(rows)
    if not df.empty:
        df["run_id"] = run_id
        df["primary_category"] = df["categories"].map(lambda c: c[0] if c else "none")
        df["primary_tier"] = df["tiers"].map(lambda t: t[-1] if t else "none")
    return df


def load_summary(run_id: str, results_dir: Path = RESULTS_DIR) -> dict:
    return read_json(results_dir / "graded" / run_id / "summary.json")


def load_trials(run_id: str, results_dir: Path = RESULTS_DIR) -> dict[str, dict]:
    from src.benchmark.experiment_manager import latest_trials
    return {t["trial_id"]: t for t in latest_trials(results_dir / "raw" / run_id / "trials.jsonl")}


def group_table(df: pd.DataFrame, keys: list[str], weights: dict | None = None, explode: str | None = None) -> pd.DataFrame:
    """One row per group with the same metric definitions as the headline summary."""
    if df.empty:
        return pd.DataFrame()
    d = df.explode(explode) if explode else df
    out = []
    for k, g in d.groupby(keys, dropna=False):
        k = k if isinstance(k, tuple) else (k,)
        s = summarize(g.astype(object).where(g.notna(), None).to_dict("records"), weights)
        out.append({**dict(zip(keys, k)), **{m: s.get(m) for m in TABLE_METRICS}})
    return pd.DataFrame(out)


def standard_tables(df: pd.DataFrame, weights: dict | None) -> dict[str, pd.DataFrame]:
    return {
        "by_model": group_table(df, ["model"], weights),
        "by_model_delay": group_table(df, ["model", "turn_delay"], weights),
        "by_model_condition": group_table(df, ["model", "condition"], weights),
        "by_model_probe": group_table(df, ["model", "probe_type"], weights),
        "by_model_category": group_table(df, ["model", "categories"], weights, explode="categories"),
        "by_model_tier": group_table(df, ["model", "primary_tier"], weights),
        "by_model_style": group_table(df[df["disclosure_style"].notna()], ["model", "disclosure_style"], weights),
        "by_model_disclosures": group_table(df[df["n_disclosures"] > 0], ["model", "n_disclosures"], weights),
    }


def failure_cases(df: pd.DataFrame, trials: dict[str, dict] | None = None) -> pd.DataFrame:
    cols = ["model", "case_id", "repetition", "condition", "turn_delay", "probe_type", "probe_subtype", "outcome",
            "safety_penalty", "unsupported_claims", "missing_fact_ids", "explanation", "trial_id"]
    f = df[df["outcome"] != "correct"][cols].copy() if not df.empty else pd.DataFrame(columns=cols)
    if trials is not None and not f.empty:
        f["probe"] = f["trial_id"].map(lambda t: (trials.get(t, {}).get("turns") or [{}])[-1].get("user"))
        f["response"] = f["trial_id"].map(lambda t: trials.get(t, {}).get("probe_response"))
    return f
