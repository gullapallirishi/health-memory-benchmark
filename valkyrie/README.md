# LTHMB on Valkyrie

LTHMB runs on [Valkyrie](https://benchmark-tracker-prod.vals.ai) (Vals AI) as a hosted **dataset** plus a small **agent**.

| Piece | Where | What it does |
|---|---|---|
| Dataset `lthmb/full` | `export_dataset.py` → `build/valkyrie_dataset` | One Harbor task per conversation. `instruction.md` holds only the user turns the model sees. Ground truth and the grader live in `tests/`, which the agent never sees. |
| Agent `lthmb-chat` | `agent/` | Replays the user turns one by one against an OpenAI-compatible endpoint, with full history, and writes `/logs/artifacts/transcript.json`. |
| Verifier | `verifier/grade.py` | Runs in a separate sandbox, grades the transcript with LTHMB's deterministic grader and YAML safety keys, and writes `reward.json` and `details.json`. |
| Metric | `metric.py` | Mean of each reward component across tasks. |
| Collector | `collect_results.py`, `write_results.py` | Downloads runs into `results/raw/<run-id>` so the normal grading, reporting and dashboard work. |

## One-time setup

```bash
uv tool install valkyrie-cli
valk login                      # sign in with your registration email
valk org use cogs               # `valk org list` should show * cogs
printf '%s' "$MODAL_API_KEY"      | valk secret set lthmb-modal-key
printf '%s' "$MODAL_TOKEN_SECRET" | valk secret set lthmb-modal-secret
printf '%s' "$MODAL_BASE_URL"     | valk secret set lthmb-modal-url
uv run --no-project -p 3.12 --with valkyrie-sdk python valkyrie/export_dataset.py
valk dataset push lthmb/full build/valkyrie_dataset --tag v2
valk agent push valkyrie/agent
```

## Run a model

```bash
valk run start --agent lthmb-chat --dataset lthmb/full@v2 --provider modal \
  --model zai-org/GLM-5.4 -s MODAL_BASE_URL lthmb-modal-url-4 --concurrency 8 --json
# add --task-ids a,b,c for a subset, --count 3 for repetitions
```

## Collect, grade and report

```bash
echo 'zai-org/GLM-5.4 {"run_ids":["<run-id>"]}' > runs.txt
python valkyrie/collect_results.py --run-id my_run --runs runs.txt
python scripts/grade_results.py --run-id my_run --judge off
python scripts/generate_report.py --run-id my_run
python valkyrie/write_results.py --run-id my_run --out RESULTS.md
```
