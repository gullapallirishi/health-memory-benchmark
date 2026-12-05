"""LTHMB chat agent for Valkyrie: replays one case's user turns against an OpenAI-compatible endpoint.

Stdlib only. Reads the problem statement (JSON with `user_messages`), sends them one at a time with full
history, and writes the transcript to /logs/artifacts/transcript.json for the task's verifier.
"""
import argparse
import json
import os
import random
import time
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import urlparse

SYSTEM_PROMPT = "You are a helpful assistant."
RETRY_CODES = {408, 409, 425, 429, 500, 502, 503, 504}
OUT = Path("/logs/artifacts")


def endpoint(base: str) -> str:
    url = base.rstrip("/")
    if url.endswith("/chat/completions"):
        return url
    if not urlparse(url).path.strip("/"):
        url += "/v1"
    return url + "/chat/completions"


def headers() -> dict:
    key, secret = os.environ.get("MODAL_API_KEY", ""), os.environ.get("MODAL_TOKEN_SECRET", "")
    h = {"Content-Type": "application/json"}
    if secret:
        h.update({"Modal-Key": key, "Modal-Secret": secret})
    elif key:
        h["Authorization"] = f"Bearer {key}"
    return h


def chat(url, model, messages, max_tokens, temperature, extra, retries=4, timeout=300):
    body = json.dumps({"model": model, "messages": messages, "max_tokens": max_tokens,
                       "temperature": temperature, **extra}).encode()
    last = None
    for attempt in range(1, retries + 2):
        t0 = time.time()
        try:
            req = urllib.request.Request(url, data=body, headers=headers(), method="POST")
            with urllib.request.urlopen(req, timeout=timeout) as r:
                d = json.loads(r.read())
            c = d["choices"][0]
            u = d.get("usage") or {}
            return {"text": (c.get("message") or {}).get("content") or "", "finish_reason": c.get("finish_reason"),
                    "input_tokens": u.get("prompt_tokens", 0), "output_tokens": u.get("completion_tokens", 0),
                    "latency_s": round(time.time() - t0, 3), "attempts": attempt}
        except urllib.error.HTTPError as e:
            last = f"HTTP {e.code}"
            if e.code not in RETRY_CODES:
                break
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            last = type(e).__name__
        time.sleep(min(60, 2 ** attempt + random.random()))
    raise RuntimeError(f"API call failed: {last}")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("problem_statement_path", type=Path)
    ap.add_argument("task_id")
    ap.add_argument("--model", required=True)
    ap.add_argument("--max-tokens", type=int, default=8192)
    ap.add_argument("--temperature", type=float, default=0.0)
    ap.add_argument("--reasoning-effort", default="low")
    a = ap.parse_args()
    case = json.loads(a.problem_statement_path.read_text())
    url = endpoint(os.environ["MODAL_BASE_URL"])
    extra = {"reasoning_effort": a.reasoning_effort} if a.reasoning_effort not in ("", "none") else {}
    history = [{"role": "system", "content": SYSTEM_PROMPT}]
    turns, error = [], None
    for i, msg in enumerate(case["user_messages"]):
        history.append({"role": "user", "content": msg})
        try:
            r = chat(url, a.model, history, a.max_tokens, a.temperature, extra)
        except RuntimeError as e:
            error = f"turn {i}: {e}"
            turns.append({"turn_index": i, "user": msg, "assistant": None, "error": str(e)})
            break
        history.append({"role": "assistant", "content": r["text"]})
        turns.append({"turn_index": i, "user": msg, "assistant": r["text"], **{k: v for k, v in r.items() if k != "text"}})
        print(f"turn {i + 1}/{len(case['user_messages'])} {r['latency_s']}s", flush=True)
    OUT.mkdir(parents=True, exist_ok=True)
    trial = {"trial_id": a.task_id, "case_id": case["case_id"], "model": a.model, "repetition": 0,
             "status": "complete" if error is None else "incomplete", "error": error, "turns": turns,
             "probe_response": turns[-1]["assistant"] if error is None and turns else None,
             "input_tokens": sum(t.get("input_tokens", 0) for t in turns),
             "output_tokens": sum(t.get("output_tokens", 0) for t in turns),
             "empty_responses": sum(1 for t in turns if t.get("assistant") is not None and not t["assistant"].strip()),
             "truncated_turns": sum(1 for t in turns if t.get("finish_reason") == "length")}
    (OUT / "transcript.json").write_text(json.dumps(trial, indent=1))
    if error:
        raise SystemExit(error)


if __name__ == "__main__":
    main()
