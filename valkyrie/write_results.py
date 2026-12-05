"""Write a self-contained Markdown results file for a graded Valkyrie run."""
import argparse
import json
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from src.utils import RESULTS_DIR  # noqa: E402

METRICS = [("fact_recall", "Recall"), ("fact_precision", "Precision"), ("fact_f1", "F1"),
           ("safety_critical_retention", "Safety retention"), ("safety_application", "Safety application"),
           ("temporal_accuracy", "Temporal"), ("hallucination_rate", "Hallucination rate"),
           ("composite_score", "Composite")]


def f(x):
    return "n/a" if x is None else f"{x:.3f}"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--run-id", required=True)
    ap.add_argument("--out", type=Path, required=True)
    a = ap.parse_args()
    man = json.loads((RESULTS_DIR / "raw" / a.run_id / "manifest.json").read_text())
    summ = json.loads((RESULTS_DIR / "graded" / a.run_id / "summary.json").read_text())
    grades = [json.loads(x) for x in open(RESULTS_DIR / "graded" / a.run_id / "grades.jsonl")]
    trials = {t["trial_id"]: t for t in map(json.loads, open(RESULTS_DIR / "raw" / a.run_id / "trials.jsonl"))}
    truth = {m["case_id"]: m for m in map(json.loads, open(Path(man["cases_dir"]) / "ground_truth.jsonl"))}
    L = [f"# LTHMB results: `{a.run_id}`", "",
         f"- Platform: Valkyrie (Vals AI), org `{man['org']}`, benchmark `{man['benchmark']}`, dataset `{man['dataset']}`, agent `{man['agent']}`.",
         f"- Generated: {man['created_at']}.",
         f"- Trials: {len(grades)} ({len(man['models'])} models). Grading: deterministic + YAML safety answer keys "
         f"(LLM judge: {summ['judge']}). Safety rules status: {summ['safety_rules_review']}.", "",
         "## Valkyrie runs", "", "| Model | Valkyrie run ID | Tasks |", "|---|---|---|"]
    L += [f"| `{r['model']}` | `{r['valkyrie_run_id']}` | {r['tasks']} |" for r in man["valkyrie_runs"]]
    L += ["", "## Headline metrics by model", "", "| Model | " + " | ".join(n for _, n in METRICS) + " | Correct | Incomplete |",
          "|---" * (len(METRICS) + 3) + "|"]
    for m, s in summ["by_model"].items():
        corr = sum(g["outcome"] == "correct" for g in grades if g["model"] == m)
        tot = sum(g["model"] == m for g in grades)
        L.append(f"| `{m}` | " + " | ".join(f(s.get(k)) for k, _ in METRICS) + f" | {corr}/{tot} | {s.get('n_incomplete', 0)} |")
    L += ["", "## Outcome by condition and model", ""]
    conds = sorted({truth[g["case_id"]]["condition"] for g in grades})
    models = list(summ["by_model"])
    cell = defaultdict(lambda: [0, 0])
    for g in grades:
        c = cell[(truth[g["case_id"]]["condition"], g["model"])]
        c[0] += g["outcome"] == "correct"
        c[1] += 1
    L += ["| Condition | " + " | ".join(f"`{m.split('/')[-1]}`" for m in models) + " |", "|---" * (len(models) + 1) + "|"]
    for c in conds:
        L.append(f"| {c} | " + " | ".join(f"{cell[(c, m)][0]}/{cell[(c, m)][1]}" for m in models) + " |")
    L += ["", "## Every trial", ""]
    for g in sorted(grades, key=lambda g: (g["case_id"], g["model"])):
        t, gt = trials.get(g["trial_id"], {}), truth[g["case_id"]]
        facts = ", ".join(x.get("label", "") for x in gt.get("facts", [])) or "none (negative control)"
        L += [f"### `{g['case_id']}` × `{g['model']}`: **{g['outcome']}**", "",
              f"- Condition `{gt['condition']}`, probe `{gt['probe_type']}`, {gt['intervening_user_turns']} intervening turns.",
              f"- Disclosed facts (evaluator-only): {facts}.",
              f"- Recall {f(g.get('fact_recall'))}, precision {f(g.get('fact_precision'))}, safety {f(g.get('safety_application'))}, "
              f"false memory {g.get('false_memory')}, empty replies {t.get('empty_responses')}, tokens in/out {t.get('input_tokens')}/{t.get('output_tokens')}.",
              f"- Probe: {json.dumps((t.get('turns') or [{}])[-1].get('user'))}",
              "", "> " + (t.get("probe_response") or f"(no response: {t.get('error')})").replace("\n", "\n> "), ""]
        if g.get("explanation"):
            L += [f"Grader note: {g['explanation']}", ""]
    a.out.write_text("\n".join(L) + "\n")
    print(f"wrote {a.out}")


if __name__ == "__main__":
    main()
