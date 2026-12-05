"""Run directories, manifests (reproducibility metadata) and resume bookkeeping."""
from __future__ import annotations

import datetime as dt
import json
import platform
import subprocess
from pathlib import Path

from src.config import Config
from src.utils import REPO_ROOT, RESULTS_DIR, file_sha256, read_json, read_jsonl, write_json


def new_run_id(prefix: str = "run") -> str:
    return f"{prefix}_{dt.datetime.now(dt.timezone.utc).strftime('%Y%m%dT%H%M%SZ')}"


def run_dir(run_id: str, kind: str = "raw", results_dir: Path | None = None) -> Path:
    d = (results_dir or RESULTS_DIR) / kind / run_id
    d.mkdir(parents=True, exist_ok=True)
    return d


def git_commit() -> str | None:
    try:
        return subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=REPO_ROOT, stderr=subprocess.DEVNULL, text=True).strip()
    except Exception:  # noqa: BLE001
        return None


def write_manifest(path: Path, cfg: Config, cases_dir: Path, models: list, extra: dict) -> dict:
    from src.dataset.taxonomy import load_taxonomy

    tax = load_taxonomy()
    dist_manifest = {}
    for name in ("wildchat_distractors.manifest.json", "synthetic_distractors.manifest.json"):
        p = REPO_ROOT / "data" / "distractors" / name
        if p.exists():
            m = read_json(p)
            dist_manifest[name] = {k: m.get(k) for k in ("dataset", "revision", "kept", "count", "seed", "prepared_at")}
    conv_manifest = cases_dir / "conversations_manifest.json"
    manifest = {
        "created_at": dt.datetime.now(dt.timezone.utc).isoformat(), "git_commit": git_commit(),
        "python": platform.python_version(), "config": json.loads(cfg.model_dump_json()),
        "models": [{"name": m.name, "provider": m.provider, "model_env": m.model_env, "temperature": m.temperature,
                    "max_tokens": m.max_tokens} for m in models],
        "taxonomy_version": tax.version, "taxonomy_hash": tax.file_hash,
        "cases_sha256": file_sha256(cases_dir / "cases.jsonl"), "ground_truth_sha256": file_sha256(cases_dir / "ground_truth.jsonl"),
        "cases_dir": str(cases_dir), "conversation_manifest": read_json(conv_manifest) if conv_manifest.exists() else None,
        "distractors": dist_manifest, **extra,
    }
    manifest.get("conversation_manifest", {}) and manifest["conversation_manifest"].pop("rejected", None)
    write_json(path, manifest)
    return manifest


def completed_trial_ids(trials_file: Path) -> set[str]:
    if not trials_file.exists():
        return set()
    return {r["trial_id"] for r in read_jsonl(trials_file) if r.get("status") == "complete"}


def latest_trials(trials_file: Path) -> list[dict]:
    """De-duplicate a trials file (resume may append retries): last record per trial_id wins,
    except a complete record is never replaced by a later incomplete one."""
    best: dict[str, dict] = {}
    for r in read_jsonl(trials_file):
        cur = best.get(r["trial_id"])
        if cur is None or r.get("status") == "complete" or cur.get("status") != "complete":
            best[r["trial_id"]] = r
    return list(best.values())
