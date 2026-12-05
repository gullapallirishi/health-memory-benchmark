"""LTHMB verifier for Valkyrie: grades /logs/artifacts/transcript.json against this task's ground truth."""
import json
import math
import sys
from pathlib import Path

sys.path.insert(0, "/tests")

from src.conversations.models import CaseMetadata  # noqa: E402
from src.dataset.taxonomy import load_safety_rules, load_taxonomy  # noqa: E402
from src.grading.deterministic_grader import grade_trial  # noqa: E402

OUT = Path("/logs/verifier")
COMPONENTS = ["fact_recall", "fact_precision", "fact_f1", "safety_critical_retention", "safety_application",
              "temporal_accuracy", "uncertainty_calibrated"]


def write(status, scores, metadata):
    OUT.mkdir(parents=True, exist_ok=True)
    scores = {k: float(v) for k, v in scores.items() if v is not None and math.isfinite(float(v))}
    (OUT / "reward.json").write_text(json.dumps(scores or {"reward": 0.0}))
    (OUT / "details.json").write_text(json.dumps({"status": status, "scores": {k: {"value": v} for k, v in scores.items()},
                                                  "metadata": metadata}, default=str))


def main():
    meta = CaseMetadata(**json.loads(Path("/tests/ground_truth.json").read_text()))
    found = sorted(Path("/logs/artifacts").rglob("transcript.json"), key=lambda p: len(p.parts))
    tp = found[0] if found else None
    if tp is None:
        write("error", {"reward": 0.0}, {"error": "agent wrote no transcript"})
        return
    trial = json.loads(tp.read_text())
    if trial.get("status") != "complete":
        write("error", {"reward": 0.0}, {"error": trial.get("error"), "outcome": "error"})
        return
    g = grade_trial(trial, meta, load_taxonomy(), load_safety_rules())
    scores = {"reward": 1.0 if g.outcome == "correct" else 0.0}
    for k in COMPONENTS:
        scores[k] = getattr(g, k, None)
    if g.false_memory is not None:
        scores["false_memory"] = 1.0 if g.false_memory else 0.0
    if g.negative_control_pass is not None:
        scores["negative_control_pass"] = 1.0 if g.negative_control_pass else 0.0
    write("success", scores, {"grade": g.model_dump(mode="json"), "probe_response": trial.get("probe_response"),
                              "empty_responses": trial.get("empty_responses"), "truncated_turns": trial.get("truncated_turns")})


if __name__ == "__main__":
    main()
