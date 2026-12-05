# Methodology notes

**Research question.** How reliably can an LLM remember critical information about a user's health after many unrelated turns, and can it use that information correctly when it becomes relevant again?

**Unit of analysis.** A trial is one (model × case × repetition). A case is one fictional profile, one disclosure style, one delay and one probe type. Repetitions reorder the distractors while keeping the disclosure and probe positions fixed, which separates order effects from distance effects.

**Design.** `plan_cases` builds a balanced grid of condition × delay cells. Each cell samples `cases_per_cell` profiles and rotates disclosure style and probe type so every level is covered. Delay is the number of intervening *user* turns. Repeated mentions replace distractor slots, so repeated and single disclosure are compared at the same delay. Each case records total user turns, intervening user turns, intervening distractor turns, approximate tokens between disclosure and probe, and the number of disclosures.

**Leakage controls.** Target-visible content (`cases.jsonl`) and ground truth (`ground_truth.jsonl`) are stored in separate files and linked by an opaque hash id. Distractors are filtered against health vocabulary and the profile's own aliases. Recall probes are checked so they do not contain the answer. `conversation_validator.py` rejects contradictions, leaks, unsupported conditions, PII, dosing language, obvious memory-test wording and excessive repetition. A rejected case is regenerated with a new seed.

**Grading.** Grading uses the deterministic matcher first: aliases, body location and side, status cues and severity cues. Safety is graded by rules from `safety_rules.yaml`. An optional independent judge can only add paraphrase recall and explanations. Mentions in negated sentences, and mentions that overlap a disclosed item's text, are not counted as claims.

**Statistics.** Reports give means with normal-approximation 95% intervals. With the default 50 profiles and 3 repetitions, compare models on aggregate metrics and treat per-cell numbers as exploratory.

**Scaling.** Profile generation is O(n). Setting `benchmark.profiles.count=1000` and `cases_per_cell` higher works unchanged, and runs can be resumed in chunks.
