#!/usr/bin/env python
"""Prepare the distractor pool: stream + filter WildChat (default) and always build the synthetic fallback."""
from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.config import ConfigError, load_config  # noqa: E402
from src.conversations.distractor_manager import prepare_synthetic, prepare_wildchat  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--config", default="config/benchmark.yaml")
    ap.add_argument("--set", action="append", default=[], metavar="KEY=VALUE", help="config override")
    ap.add_argument("--synthetic-only", action="store_true", help="skip WildChat (offline mode)")
    ap.add_argument("--max-scan", type=int, help="override benchmark.distractors.wildchat.max_scan")
    ap.add_argument("--target", type=int, help="override benchmark.distractors.wildchat.target_pool_size")
    a = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    for noisy in ("httpx", "httpcore", "huggingface_hub", "datasets", "fsspec"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
    try:
        cfg = load_config(a.config, a.set)
    except ConfigError as e:
        print(e, file=sys.stderr)
        return 2
    d = cfg.benchmark.distractors
    if a.max_scan:
        d.wildchat.max_scan = a.max_scan
    if a.target:
        d.wildchat.target_pool_size = a.target
    print("synthetic:", json.dumps(prepare_synthetic(d, cfg.benchmark.random_seed)))
    if a.synthetic_only or d.source != "wildchat":
        return 0
    try:
        m = prepare_wildchat(d)
        print("wildchat:", json.dumps({k: m[k] for k in ("revision", "scanned_messages", "kept", "rejected", "topic_counts")}))
    except Exception as e:  # noqa: BLE001
        print(f"WildChat unavailable ({type(e).__name__}: {e}); benchmark will use the synthetic fallback.", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
