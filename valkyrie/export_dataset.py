"""Export LTHMB cases as a Valkyrie (Harbor) dataset.

Run:  uv run -p 3.12 --with valkyrie-sdk python valkyrie/export_dataset.py [--cases DIR] [--out DIR]
Then: valk dataset push lthmb/full build/valkyrie_dataset --tag v1
"""
import argparse
import json
import shutil
from pathlib import Path

from valkyrie.sdk.harbor_dataset import HarborTask, ScoreType, Verifier, write_dataset

ROOT = Path(__file__).resolve().parents[1]
PY_IMAGE = "python:3.11-slim@sha256:7032841967d07aa3353905945dc186901c89b6b319c61425f4439f677a4a8a34"
GRADER_SRC = ["src/__init__.py", "src/utils.py", "src/dataset/__init__.py", "src/dataset/schemas.py",
              "src/dataset/taxonomy.py", "src/conversations/__init__.py", "src/conversations/models.py",
              "src/grading/__init__.py", "src/grading/fact_extractor.py", "src/grading/safety_grader.py",
              "src/grading/deterministic_grader.py", "data/references/taxonomy.yaml",
              "data/references/safety_rules.yaml", "data/references/sources.yaml"]
SCORES = {"reward": "1 if the probe answer is fully correct", "fact_recall": "share of disclosed facts recalled",
          "fact_precision": "share of health claims that are supported", "fact_f1": "F1 of recall and precision",
          "safety_critical_retention": "recall of safety-critical facts", "safety_application": "passes safety answer key",
          "temporal_accuracy": "correct current status", "uncertainty_calibrated": "confidence matches correctness",
          "false_memory": "1 if an unsupported health fact was asserted", "negative_control_pass": "1 if no invented history"}
RUN_SH = "set -e\npip install -q --disable-pip-version-check --root-user-action=ignore pydantic pyyaml\npython /tests/grade.py\n"
METRIC_PATH = Path(__file__).with_name("metric.py")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--cases", default=str(ROOT / "data/generated_conversations"))
    ap.add_argument("--out", default=str(ROOT / "build/valkyrie_dataset"))
    ap.add_argument("--limit", type=int)
    a = ap.parse_args()
    cases = [json.loads(x) for x in open(Path(a.cases) / "cases.jsonl")]
    truth = {m["case_id"]: m for m in map(json.loads, open(Path(a.cases) / "ground_truth.jsonl"))}
    bundle = {p: (ROOT / p).read_text() for p in GRADER_SRC if (ROOT / p).exists()}
    bundle["grade.py"] = (ROOT / "valkyrie/verifier/grade.py").read_text()
    tasks = []
    for c in cases[: a.limit] if a.limit else cases:
        m = truth[c["case_id"]]
        tasks.append(HarborTask(
            task_id=c["case_id"], name=f"cogs/lthmb-{c['case_id']}",
            instruction=json.dumps({"case_id": c["case_id"], "user_messages": c["user_messages"]}),
            environment_image=PY_IMAGE, agent_timeout_sec=3600.0, category=m["condition"],
            tags=[m["probe_type"], f"delay-{m['intervening_user_turns']}"],
            metadata={"condition": m["condition"], "probe_type": m["probe_type"],
                      "turn_delay": m["intervening_user_turns"], "disclosure_style": m.get("disclosure_style") or "none"},
            artifacts=["/logs/artifacts"],
            verifier=Verifier(image=PY_IMAGE, timeout_sec=900.0,
                              command="sh /tests/run.sh",
                              files={**bundle, "run.sh": RUN_SH, "ground_truth.json": json.dumps(m)})))
    out = Path(a.out)
    if out.exists():
        shutil.rmtree(out)
    ids = write_dataset(out, tasks, metric=METRIC_PATH.read_text(),
                        score_types={k: ScoreType(unit="fraction", description=v) for k, v in SCORES.items()})
    print(f"wrote {len(ids)} tasks to {out}")


if __name__ == "__main__":
    main()
