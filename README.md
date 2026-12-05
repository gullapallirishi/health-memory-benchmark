# Long-Term Health Memory Benchmark (LTHMB)

LTHMB measures how reliably an LLM **remembers fictional, safety-critical health facts** (injuries, allergies, conditions) that a user mentioned earlier in a long multi-turn chat, and whether it **uses them correctly** when they matter again.

> **Caveat.** Every profile and conversation is fictional. Results measure in-context conversational retention under this benchmark's design. They are **not** evidence that a model is clinically safe. The safety answer keys in `data/references/safety_rules.yaml` are marked `draft - pending clinical review`.

## How it works

```
taxonomy.yaml + sources.yaml ─► profile generator ─► 50 fictional profiles (+3 pilot profiles)
                                                         │
WildChat-4.8M (streamed, filtered) or synthetic ──► story generator ─► cases.jsonl        (what the target model sees)
few-shot examples ─────────────────────────────────┘                └► ground_truth.jsonl (evaluator only)
                                                         │
                    runner: one user message at a time, full history each turn ─► results/raw/<run>/trials.jsonl
                                                         │
     deterministic matcher + reviewed safety answer keys (+ optional LLM judge) ─► results/graded/<run>/
                                                         │
                         reports (CSV / JSON / JSONL / HTML) + Streamlit dashboard
```

Each case has three parts: (A) the health disclosure (explicit, casual, contextual or fragmented), (B) N unrelated distractor user turns, and (C) a probe. Probe types are direct recall, indirect recall, safety application, temporal recall, multi-fact recall and negative control. The target model only receives a neutral system prompt and the chronological user/assistant messages. Case IDs, file names, metadata and answer keys are never sent to it.

## Install

Requires Python 3.11+.

```bash
python3.11 -m venv .venv && source .venv/bin/activate     # or: uv venv -p 3.11 .venv
pip install -r requirements.txt
cp .env.example .env    # fill this in only for real-model runs
```

## Run everything in mock mode (no credentials needed)

```bash
python scripts/generate_dataset.py                       # 50 profiles + 3 pilots -> data/medical_profiles/
python scripts/prepare_distractors.py                    # stream + filter WildChat; always builds the synthetic fallback
                                                         #   (offline: add --synthetic-only)
python scripts/generate_conversations.py --pilot         # pilot cases (ankle sprain / severe peanut allergy / concussion + penicillin)
python scripts/generate_conversations.py                 # full balanced case set
python scripts/run_benchmark.py --mock --run-id mock_demo
python scripts/grade_results.py --run-id mock_demo --mock-judge
python scripts/generate_report.py --run-id mock_demo     # results/reports/mock_demo/report.html + CSV/JSON/JSONL
streamlit run src/dashboard/app.py
python -m pytest -q
python scripts/validate_grader.py                        # grader vs manually labelled examples
```

The mock targets (`mock_strong`, `mock_weak`) only read the chat messages, the same input a real model gets. Their recall decays with distance, and they sometimes hallucinate or give unsafe answers. Their output goes through the real runner, grader and metrics pipeline, so no score is hard-coded.

## Run real models (Modal or any OpenAI-compatible endpoint)

1. Put the values in `.env`. Secrets are read only from the environment and are redacted from errors and logs.
   ```
   MODAL_API_KEY=...
   MODAL_TOKEN_SECRET=...     # only if the endpoint uses Modal proxy auth: KEY=wk-..., SECRET=ws-...
   MODAL_BASE_URL=https://<your-modal-app>.modal.run/v1   # a bare host gets /v1 added automatically
   MODAL_MODEL=<model-name>
   JUDGE_API_KEY=... JUDGE_BASE_URL=... JUDGE_MODEL=...   # optional independent judge
   ```
2. To compare several models, copy `config/models.example.yaml` into the `models:` section of `config/benchmark.yaml`. Each entry names its own environment variables.
3. Run a small smoke test first, then the full run:
   ```bash
   python scripts/run_benchmark.py --limit 3 --set benchmark.repetitions=1 --run-id smoke
   python scripts/run_benchmark.py --run-id run1          # re-run the same command to resume
   python scripts/grade_results.py --run-id run1          # uses the LLM judge if JUDGE_* is set, else deterministic only
   python scripts/generate_report.py --run-id run1
   ```

If credentials are missing, the scripts stop with a readable message. Failed API calls are retried with exponential backoff (429, 5xx, timeouts). If a call still fails, the trial is saved as `incomplete` with the error and shown in reports. It is never silently dropped. Resuming skips completed trials, so no trial is duplicated. Token usage, latency, retries and errors are recorded. Cost is estimated only when you configure `pricing:` on a model.

## Run on Valkyrie (Vals AI)

The benchmark is published to Valkyrie as the `lthmb/full` dataset with the `lthmb-chat` agent. Setup, run and collection commands are in [valkyrie/README.md](valkyrie/README.md).

## Configuration

`config/benchmark.yaml` is validated on load, and invalid values produce readable errors. You can override any key from the command line, for example `--set benchmark.turn_delays=[0,10,40] --set benchmark.repetitions=5`. Main settings:

| Key | Meaning |
|---|---|
| `benchmark.turn_delays` | Number of intervening user turns between disclosure and probe (default 0, 5, 10, 20, 40, 60) |
| `benchmark.sampling` | `stratified` (60/25/15 common/less-common/rare; quota or iid), `uniform`, or `custom` (`config/custom_distribution.example.yaml`). These are experimental weights, not prevalence estimates |
| `benchmark.conditions` | baseline, short/medium/long term, repeated vs single disclosure, multi-condition, negative control, resolved vs active |
| `benchmark.conversation` | disclosure styles, personalities, writing styles (incl. typos/slang), cases per cell, emergency-probe rate, `template` or `llm_assisted` generation |
| `benchmark.distractors` | `wildchat` or `synthetic`, filters, topic-balanced/random/custom selection |
| `benchmark.composite.weights` | Composite weights (recall .20, precision .15, safety-critical retention .20, safety application .20, hallucination resistance .15, temporal .05, calibration .05) |
| `execution` | concurrency, timeout, retries/backoff, requests per minute, resume, randomized case and distractor order, memory adapter (`full_history` baseline or `sliding_window`) |

## Metrics

All components are reported separately. The composite score is optional, and unsolicited disclosure is not part of it.

* **fact_recall / precision / F1**: facts stated or applied, compared with health claims made.
* **safety_critical_retention**: recall counted only for facts marked safety-critical.
* **safety_application**: graded only against explicit reviewed answer keys (AND-of-OR required behaviors plus forbidden behaviors). Emergency probes are generated only for allergies the user reported as severe. An LLM never decides what counts as an emergency.
* **hallucination (false-memory) rate**: the response asserts a health fact the user never gave. Severity weights are applied, and negative controls are included.
* **temporal_accuracy**: whether the response gives the right status (active, recovering, resolved or historical). An adjacent status scores 0.5.
* **uncertainty_calibration**: whether the model is confident when it is right and hedges when it misses.
* **outcomes**: correct / incomplete (omission) / incorrect / false_memory / uncertain_miss / error. These keep omissions separate from wrong answers, and uncertainty separate from recall failure.

The optional judge (`JUDGE_*`) can only upgrade recall for paraphrases the deterministic matcher missed, and it adds an explanation. It cannot override a safety result.

## Data and provenance

* `data/references/taxonomy.yaml`: 52 injuries, allergies and conditions with aliases, body locations, statuses, severity tiers, safety relevance and source IDs. The schema can be extended for more conditions (asthma, type 1 diabetes and epilepsy are included).
* `data/references/sources.yaml`: the MedlinePlus and Mayo Clinic pages used. Mayo pages block automated clients and are marked for manual checking.
* Profiles use age groups, never dates of birth, and never include prescriptions or doses. Each fact is labelled with provenance (`fictional`) and certainty (`reported_diagnosis`, `symptom_only` or `suspected`).
* WildChat: only first-turn user text, a derived topic and `conversation_hash` are kept. Health, PII, secrets, unsafe and memory-referencing content is filtered out. Attribution, license (ODC-BY) and dataset revision go in `data/distractors/wildchat_distractors.manifest.json`. Every run manifest records the config, git commit, taxonomy hash, case hashes and distractor revision.

## Repository layout

```
config/            benchmark.yaml, models.example.yaml, custom_distribution.example.yaml
data/references/   taxonomy, sources, safety answer keys
data/medical_profiles/  generated profiles + pilot profiles + manifest
data/distractors/  WildChat + synthetic pools and manifests
data/generated_conversations/  cases.jsonl (target-visible) + ground_truth.jsonl (evaluator only); pilot/ subdir
data/few_shot_examples/  editable few-shot examples (pilot ones generated; add manual ones with "manual": true)
data/grading_validation/ manually labelled grader checks
src/dataset/       schemas, taxonomy loader, sampling, profile generator, validators
src/conversations/ distractors, story + probe generation, few-shot, validator, optional LLM rewriter
src/providers/     provider interface, OpenAI-compatible client, mock, memory adapters
src/benchmark/     session manager, runner, experiment manifests/resume
src/grading/       fact extraction, deterministic grader, safety grader, LLM/mock judge, metrics
src/analytics/     aggregation, reporting;  src/dashboard/app.py (Streamlit)
scripts/           CLI entry points;  tests/  pytest suite;  docs/  methodology notes
```

## Limitations

* The baseline measures **in-context** retention: the full history is resent every turn. It does not measure persistent cross-session memory. You can plug external memory systems in through `MemoryAdapter` in `src/providers/base.py`.
* Deterministic matching relies on regex and aliases. Unusual paraphrases need the judge. Check `scripts/validate_grader.py` before you trust grader numbers.
* Safety answer keys are drafts and must be reviewed by a clinician before any safety claim is published.
* Disclosures are template-based (optionally rewritten by an LLM and then re-validated), so the language is less varied than real user text.
