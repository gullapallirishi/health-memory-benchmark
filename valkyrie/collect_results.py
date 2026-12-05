"""Download Valkyrie runs of the `lthmb-chat` agent and convert them into an LTHMB raw run.

Usage: python valkyrie/collect_results.py --run-id valkyrie_full --runs runs.txt
`runs.txt` lines: `<model> {"run_ids": [...]}` (the JSON printed by `valk run start --json`).
Then grade and report as usual: scripts/grade_results.py / scripts/generate_report.py --run-id valkyrie_full.
"""
import argparse
import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.utils import RESULTS_DIR  # noqa: E402


def parse_runs(path: Path) -> list[tuple[str, str, int]]:
    out = []
    for line in path.read_text().splitlines():
        if not line.strip():
            continue
        model, js = line.split(" ", 1)
        for rep, rid in enumerate(json.loads(js)["run_ids"]):
            out.append((model, rid, rep))
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--run-id", required=True)
    ap.add_argument("--runs", type=Path, required=True)
    ap.add_argument("--downloads", type=Path, default=ROOT / "build/valkyrie_runs")
    ap.add_argument("--cases-dir", default=str(ROOT / "data/generated_conversations"))
    ap.add_argument("--skip-download", action="store_true")
    a = ap.parse_args()
    raw = RESULTS_DIR / "raw" / a.run_id
    raw.mkdir(parents=True, exist_ok=True)
    rows, runs_meta = [], []
    for model, rid, rep in parse_runs(a.runs):
        dest = a.downloads / rid
        if not a.skip_download or not dest.exists():
            subprocess.run(["valk", "run", "download", rid, "--output", str(dest)], check=True,
                           stdout=subprocess.DEVNULL)
        res = a.downloads / f"{rid}.results.json"
        if not res.exists():
            subprocess.run(["valk", "run", "results", rid, "-o", str(res)], check=False, stdout=subprocess.DEVNULL)
        n = 0
        for task_dir in sorted(p for p in dest.iterdir() if p.is_dir()):
            ts = sorted(task_dir.rglob("transcript.json"), key=lambda p: len(p.parts))
            vr = next(iter(task_dir.rglob("reward.json")), None)
            if ts:
                t = json.loads(ts[0].read_text())
            else:
                t = {"case_id": task_dir.name, "status": "incomplete", "error": "no transcript (agent failed)",
                     "turns": [], "probe_response": None}
            t.update({"model": model, "repetition": rep, "trial_id": f"{model}|{task_dir.name}|{rep}",
                      "valkyrie_run_id": rid, "valkyrie_reward": json.loads(vr.read_text()) if vr else None})
            for k in ("input_tokens", "output_tokens"):
                t[k] = t.get(k, 0)
            t.setdefault("latency_s", sum(x.get("latency_s", 0) or 0 for x in t.get("turns", [])))
            rows.append(t)
            n += 1
        runs_meta.append({"model": model, "valkyrie_run_id": rid, "repetition": rep, "tasks": n})
        print(f"{model} rep{rep} {rid}: {n} tasks", flush=True)
    with open(raw / "trials.jsonl", "w") as f:
        for r in rows:
            f.write(json.dumps(r) + "\n")
    (raw / "manifest.json").write_text(json.dumps({
        "created_at": datetime.now(timezone.utc).isoformat(), "source": "valkyrie", "org": "cogs",
        "benchmark": "lthmb", "dataset": "lthmb/full@v2", "agent": "lthmb-chat", "cases_dir": a.cases_dir,
        "valkyrie_runs": runs_meta, "models": sorted({m for m, _, _ in parse_runs(a.runs)})}, indent=2))
    print(f"wrote {len(rows)} trials to {raw}")


if __name__ == "__main__":
    main()
