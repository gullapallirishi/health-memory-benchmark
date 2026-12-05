"""Shared helpers: paths, deterministic seeding, JSON/JSONL IO, hashing and secret redaction."""
from __future__ import annotations

import hashlib
import json
import os
import random
from pathlib import Path
from typing import Any, Iterable, Iterator

from pydantic import BaseModel

REPO_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = REPO_ROOT / "data"
RESULTS_DIR = REPO_ROOT / "results"
REFERENCES_DIR = DATA_DIR / "references"


def stable_hash(*parts: Any, length: int = 12) -> str:
    """Return a short deterministic hex digest of ``parts`` (stable across processes)."""
    h = hashlib.sha256("||".join(json.dumps(p, sort_keys=True, default=str) for p in parts).encode())
    return h.hexdigest()[:length]


def derive_seed(*parts: Any) -> int:
    """Derive a reproducible 32-bit integer seed from arbitrary parts."""
    return int(stable_hash(*parts, length=8), 16)


def rng_for(*parts: Any) -> random.Random:
    """Return a ``random.Random`` seeded deterministically from ``parts``."""
    return random.Random(derive_seed(*parts))


def file_sha256(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _to_jsonable(obj: Any) -> Any:
    if isinstance(obj, BaseModel):
        return obj.model_dump(mode="json")
    return obj


def write_json(path: Path, obj: Any) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(_to_jsonable(obj), indent=2, ensure_ascii=False, default=str) + "\n")


def read_json(path: Path) -> Any:
    return json.loads(Path(path).read_text())


def write_jsonl(path: Path, rows: Iterable[Any]) -> int:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    n = 0
    with path.open("w") as f:
        for r in rows:
            f.write(json.dumps(_to_jsonable(r), ensure_ascii=False, default=str) + "\n")
            n += 1
    return n


def append_jsonl(path: Path, row: Any) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a") as f:
        f.write(json.dumps(_to_jsonable(row), ensure_ascii=False, default=str) + "\n")
        f.flush()
        os.fsync(f.fileno())


def read_jsonl(path: Path) -> Iterator[dict]:
    path = Path(path)
    if not path.exists():
        return
    with path.open() as f:
        for line in f:
            line = line.strip()
            if line:
                try:
                    yield json.loads(line)
                except json.JSONDecodeError:
                    # A partially written final line from an interrupted run is skipped.
                    continue


def approx_tokens(text: str) -> int:
    """Cheap provider-agnostic token estimate (~4 characters per token)."""
    return max(1, (len(text) + 3) // 4) if text else 0


class SecretRedactor:
    """Removes configured secret values from any string before it is logged or saved."""

    def __init__(self, secrets: Iterable[str] = ()):  # noqa: D401
        self._secrets = sorted({s for s in secrets if s and len(s) >= 4}, key=len, reverse=True)

    def add(self, secret: str | None) -> None:
        if secret and len(secret) >= 4 and secret not in self._secrets:
            self._secrets.append(secret)
            self._secrets.sort(key=len, reverse=True)

    def __call__(self, text: Any) -> Any:
        if not isinstance(text, str):
            return text
        for s in self._secrets:
            text = text.replace(s, "[REDACTED]")
        return text


REDACTOR = SecretRedactor()
