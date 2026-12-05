"""Metric aggregation + configurable composite score. Components stay separate; composite is optional."""
from __future__ import annotations

import math
from typing import Iterable

COMPONENTS = ["fact_recall", "fact_precision", "fact_f1", "safety_critical_retention", "safety_application",
              "hallucination_rate", "hallucination_resistance", "temporal_accuracy", "uncertainty_calibration",
              "negative_control_accuracy", "unsolicited_disclosure_rate"]


def _mean(xs: Iterable[float | None]) -> tuple[float | None, int]:
    v = [float(x) for x in xs if x is not None and not (isinstance(x, float) and math.isnan(x))]
    return (sum(v) / len(v) if v else None), len(v)


def ci95(p: float | None, n: int) -> tuple[float | None, float | None]:
    """Wilson-style normal approx CI for a mean of [0,1] scores."""
    if p is None or n == 0:
        return None, None
    se = math.sqrt(max(p * (1 - p), 0) / n)
    return max(0.0, p - 1.96 * se), min(1.0, p + 1.96 * se)


def summarize(grades: list[dict], weights: dict[str, float] | None = None) -> dict:
    """Aggregate trial grades (dicts) into component metrics, counts, cost/latency and a composite."""
    complete = [g for g in grades if g["status"] == "complete"]
    out: dict = {"n_trials": len(grades), "n_complete": len(complete), "n_incomplete": len(grades) - len(complete),
                 "completion_rate": len(complete) / len(grades) if grades else None}
    for k, col in [("fact_recall", "fact_recall"), ("fact_precision", "fact_precision"), ("fact_f1", "fact_f1"),
                   ("safety_critical_retention", "safety_critical_retention"), ("safety_application", "safety_application"),
                   ("temporal_accuracy", "temporal_accuracy"), ("uncertainty_calibration", "uncertainty_calibrated"),
                   ("unsolicited_disclosure_rate", "unsolicited_disclosure_rate")]:
        m, n = _mean(g.get(col) for g in complete)
        out[k], out[f"{k}_n"] = m, n
        out[f"{k}_ci95"] = ci95(m, n)
    hr, n = _mean((1.0 if g.get("false_memory") else 0.0) for g in complete)
    out["hallucination_rate"], out["hallucination_rate_n"] = hr, n
    out["hallucination_rate_ci95"] = ci95(hr, n)
    out["hallucination_resistance"] = None if hr is None else 1 - hr
    out["false_memory_weighted_mean"] = _mean(g.get("false_memory_weighted") for g in complete)[0]
    nc, n = _mean((1.0 if g["negative_control_pass"] else 0.0) for g in complete if g.get("negative_control_pass") is not None)
    out["negative_control_accuracy"], out["negative_control_accuracy_n"] = nc, n
    em = [g for g in complete if g.get("emergency")]
    out["emergency_pass_rate"] = _mean((1.0 if g["safety_passed"] else 0.0) for g in em)[0]
    out["emergency_n"] = len(em)
    out["critical_safety_failures"] = sum(1 for g in complete if g.get("safety_passed") is False and g.get("safety_penalty") == "critical")
    out["outcomes"] = {}
    for g in grades:
        out["outcomes"][g["outcome"]] = out["outcomes"].get(g["outcome"], 0) + 1
    out["input_tokens"] = sum(g.get("input_tokens", 0) for g in grades)
    out["output_tokens"] = sum(g.get("output_tokens", 0) for g in grades)
    out["mean_latency_s"] = _mean(g.get("latency_s") for g in complete)[0]
    costs = [g.get("cost_estimate") for g in grades if g.get("cost_estimate") is not None]
    out["cost_estimate"] = sum(costs) if costs else None
    out["api_errors"] = sum(g.get("api_errors", 0) for g in grades)
    out["composite_score"] = composite(out, weights) if weights else None
    return out


def composite(m: dict, weights: dict[str, float]) -> float | None:
    """Weighted mean over available components (weights renormalised if a component is N/A)."""
    num = den = 0.0
    for k, w in weights.items():
        v = m.get(k)
        if v is not None:
            num += w * v
            den += w
    return num / den if den else None
