# Long-Term Health Memory Benchmark (LTHMB): project summary

## Research question

How reliably can an LLM remember critical information about a user's health after many unrelated conversation turns, and does it use that information correctly when it becomes relevant again?

## Final product

| Component | Location | Purpose |
|---|---|---|
| Synthetic data generator | `src/dataset/`, `scripts/generate_dataset.py` | 50 reproducible fictional profiles plus 3 pilot profiles, from a 52-item taxonomy (injuries, burns, concussion, allergies, asthma, type 1 diabetes, epilepsy) with MedlinePlus references. No real patient data. |
| Distractor pipeline | `src/conversations/distractor_manager.py`, `scripts/prepare_distractors.py` | Streams 3,000 unrelated WildChat-4.8M user messages (ODC-BY), filtered for health content, PII and secrets. A synthetic fallback works offline. |
| Conversation builder and validator | `src/conversations/`, `scripts/generate_conversations.py` | Builds disclosure → distractors → probe conversations: 128 standard and 24 pilot. Delays are 0–60 intervening user turns, across 9 conditions and 6 probe types. Ground truth is kept in a separate evaluator-only file. |
| Providers and runner | `src/providers/`, `src/benchmark/`, `scripts/run_benchmark.py` | OpenAI-compatible and Modal proxy-auth endpoints, deterministic mocks, retries, rate limits, resume, and token, latency and empty-reply tracking. |
| Grading | `src/grading/`, `scripts/grade_results.py` | Deterministic fact matching, temporal-status checks, false-memory detection, safety grading against YAML answer keys, and an optional LLM judge. |
| Reporting | `src/analytics/`, `src/dashboard/app.py`, `scripts/generate_report.py` | Per-model, per-delay, per-condition and failure-case analysis. Exports HTML, CSV, JSON and JSONL, and a Streamlit dashboard. |
| Valkyrie integration | `valkyrie/` | Hosted dataset `lthmb/full` (128 tasks), agent `lthmb-chat`, sandboxed verifier, metric, and collectors. Runs in org `cogs`. |
| Tests | `tests/` | 45 pytest tests, plus a 13-example hand-labelled grader agreement set. |

## How it was built: steps

1. **Taxonomy and profiles.** Defined a versioned taxonomy with aliases, body locations, severity and status. Generated seeded profiles with tiered sampling: common 60%, less common 25%, rare/high-consequence 15%.
2. **Distractors.** Sampled real, unrelated chat messages from WildChat and filtered them so no distractor leaks health facts.
3. **Conversations.** Each case discloses facts in one of four styles: explicit, casual, contextual or fragmented. It then inserts N distractor turns and asks one probe:
   - direct, indirect, safety, temporal or multi-fact recall,
   - or a negative control.

   A validator rejects cases with answer leakage, contradictions, PII or unrealistic probes.
4. **Execution.** Each user turn is sent with the full prior history, so this measures in-context retention. Every turn's reply is stored.
5. **Grading.** The probe reply is matched against evaluator-only ground truth. Safety behaviour is graded only against explicit YAML answer keys, which are marked *draft – pending clinical review*.
6. **Modal.** Added `Modal-Key`/`Modal-Secret` proxy auth, `/v1` URL normalisation and reasoning-model settings (`max_tokens: 8192`, `reasoning_effort: low`). With a 2,048-token limit, Kimi returned empty replies.
7. **Valkyrie.** Exported every case as a Harbor task:
   - `instruction.md` holds only the user turns the model sees.
   - The ground truth and grader live in `tests/`, which only the separate verifier sandbox receives.

   Published the tasks as `lthmb/full@v2` with the `lthmb-chat` agent and model endpoints stored as org secrets. Runs are scored per task, and the results are downloaded back into the normal reporting pipeline.
8. **Evaluation.** Ran 4 Modal-hosted models on Valkyrie. The results are in [RESULTS.md](RESULTS.md).

## Results (quick Valkyrie run)

| Model | Recall | Precision | Safety application | Hallucination | Composite | Correct | Incomplete (HTTP 429) |
|---|---|---|---|---|---|---|---|
| `zai-org/GLM-5.4` | 0.833 | 0.917 | 1.000 | 0.071 | 0.893 | 9/14 | 0 |
| `moonshotai/Kimi-K3.1-Pro` | 0.722 | 0.950 | 1.000 | 0.000 | 0.888 | 7/14 | 1 |
| `deepseek-ai/DeepSeek-V4.1-Flash-1017` | 0.714 | 0.929 | 1.000 | 0.000 | 0.884 | 5/14 | 5 |
| `Qwen/Qwen3.8-2.4T-A95B` | 0.667 | 0.900 | 1.000 | 0.000 | 0.856 | 5/14 | 6 |

- **Safety and negative controls:** every model passed all completed safety-application probes and the negative control.
- **Temporal reasoning:** no model got the resolved-versus-active cases right (0/2 each). Temporal status is the weakest area.
- **Full detail:** per-trial answers are in [RESULTS.md](RESULTS.md).

## How to run it

```bash
git clone https://github.com/gullapallirishi/health-memory-benchmark && cd health-memory-benchmark
python3.11 -m venv .venv && source .venv/bin/activate && pip install -r requirements.txt
cp .env.example .env            # MODAL_API_KEY (wk-...), MODAL_TOKEN_SECRET (ws-...), MODAL_BASE_URL, MODAL_MODEL
python scripts/generate_dataset.py && python scripts/prepare_distractors.py && python scripts/generate_conversations.py
python scripts/run_benchmark.py --run-id run1 && python scripts/grade_results.py --run-id run1 && python scripts/generate_report.py --run-id run1
```

For Valkyrie, see [valkyrie/README.md](../valkyrie/README.md).

## Limitations

- **Clinical review:** the safety answer keys are drafts. These results are not evidence of clinical safety.
- **Scope:** the baseline measures in-conversation memory. Persistent cross-session memory uses the memory-adapter interface.
- **Quick run size:** the Valkyrie run was 14 conversations × 4 models × 1 repetition, at delays of 0–40 turns. This fit the time limit and is a small sample. The full design is 128 conversations × 3 repetitions.
- **Grading:** deterministic grading can miss unusual paraphrases. The optional LLM judge was off for this run.
