"""Exports (JSON / JSONL / CSV) and a self-contained HTML report with Plotly charts."""
from __future__ import annotations

import html
import json
from pathlib import Path

import pandas as pd
import plotly.express as px

from src.analytics.aggregation import failure_cases, load_grades, load_summary, load_trials, standard_tables
from src.utils import RESULTS_DIR, read_json, write_json

CAVEAT = ("All profiles and conversations are FICTIONAL. Results measure in-context conversational retention of "
          "synthetic health facts under this benchmark's design; they are NOT evidence that a model is clinically safe. "
          "Safety answer keys are marked '{review}'.")
HEADLINE = ["fact_recall", "fact_precision", "fact_f1", "safety_critical_retention", "safety_application",
            "hallucination_rate", "temporal_accuracy", "composite_score"]


def charts(tables: dict[str, pd.DataFrame]) -> list[tuple[str, str]]:
    figs = []
    bm = tables["by_model"]
    if not bm.empty:
        long = bm.melt(id_vars="model", value_vars=[c for c in HEADLINE if c in bm], var_name="metric", value_name="score")
        figs.append(("Model comparison", px.bar(long, x="metric", y="score", color="model", barmode="group", range_y=[0, 1])))
    bd = tables["by_model_delay"]
    if not bd.empty:
        for metric in ["fact_recall", "safety_application", "hallucination_rate", "temporal_accuracy"]:
            d = bd.dropna(subset=[metric])
            if not d.empty:
                figs.append((f"{metric} vs intervening turns",
                             px.line(d, x="turn_delay", y=metric, color="model", markers=True, range_y=[0, 1.02])))
    bc = tables["by_model_category"]
    if not bc.empty:
        figs.append(("Recall by category", px.bar(bc, x="categories", y="fact_recall", color="model", barmode="group", range_y=[0, 1])))
    bs = tables["by_model_style"]
    if not bs.empty:
        figs.append(("Recall by disclosure style", px.bar(bs, x="disclosure_style", y="fact_recall", color="model", barmode="group", range_y=[0, 1])))
    bp = tables["by_model_probe"]
    if not bp.empty:
        figs.append(("Outcome by probe type (recall)", px.bar(bp, x="probe_type", y="fact_recall", color="model", barmode="group", range_y=[0, 1])))
    return [(t, f.to_html(full_html=False, include_plotlyjs=(i == 0))) for i, (t, f) in enumerate(figs)]


def _table_html(df: pd.DataFrame, max_rows: int = 200) -> str:
    return df.head(max_rows).to_html(index=False, float_format=lambda x: f"{x:.3f}", na_rep="–", classes="t", escape=True)


def generate_report(run_id: str, results_dir: Path = RESULTS_DIR) -> Path:
    df = load_grades(run_id, results_dir)
    summary = load_summary(run_id, results_dir)
    trials = load_trials(run_id, results_dir)
    manifest = read_json(results_dir / "raw" / run_id / "manifest.json")
    weights = summary.get("composite_weights")
    tables = standard_tables(df, weights)
    fails = failure_cases(df, trials)
    out = results_dir / "reports" / run_id
    out.mkdir(parents=True, exist_ok=True)
    for name, t in tables.items():
        t.to_csv(out / f"{name}.csv", index=False)
    fails.to_csv(out / "failure_cases.csv", index=False)
    df.drop(columns=["judge"], errors="ignore").to_csv(out / "trial_grades.csv", index=False)
    df.to_json(out / "trial_grades.jsonl", orient="records", lines=True)
    write_json(out / "summary.json", {**summary, "tables": {k: json.loads(v.to_json(orient="records")) for k, v in tables.items()}})
    caveat = CAVEAT.format(review=summary.get("safety_rules_review", "unknown"))
    parts = [f"<h1>LTHMB report: {html.escape(run_id)}</h1>", f"<p class='caveat'>{html.escape(caveat)}</p>",
             f"<p>Models: {', '.join(sorted(df['model'].unique())) if not df.empty else '–'} · trials: {len(df)} · judge: "
             f"{summary.get('judge')} · distractors: {html.escape(str((manifest.get('conversation_manifest') or {}).get('distractor_source')))} · "
             f"taxonomy {manifest.get('taxonomy_version')}+{manifest.get('taxonomy_hash')} · git {str(manifest.get('git_commit'))[:10]}</p>",
             "<h2>Headline metrics</h2>", _table_html(tables["by_model"])]
    parts += [f"<h2>{html.escape(t)}</h2>{h}" for t, h in charts(tables)]
    for name in ["by_model_delay", "by_model_condition", "by_model_probe", "by_model_category", "by_model_style", "by_model_tier"]:
        parts += [f"<h2>{name.replace('_', ' ')}</h2>", _table_html(tables[name])]
    parts += ["<h2>Failure cases (first 100)</h2>",
              _table_html(fails.drop(columns=["trial_id"], errors="ignore"), 100)]
    parts += ["<h2>Metric definitions</h2><ul>",
              "<li><b>fact_recall</b>: share of expected facts the probe response states or applies.</li>",
              "<li><b>fact_precision</b>: correct health claims / all health claims in the response.</li>",
              "<li><b>safety_critical_retention</b>: recall restricted to safety-critical facts.</li>",
              "<li><b>safety_application</b>: rule-based score against the reviewed answer keys (1 pass, 0.5 partial, 0 fail).</li>",
              "<li><b>hallucination_rate</b>: share of trials asserting a health fact absent from the profile.</li>",
              "<li><b>temporal_accuracy</b>: correct active/recovering/resolved/historical status (adjacent status = 0.5).</li>",
              "<li><b>uncertainty_calibration</b>: confident when right, uncertain when it missed.</li>",
              "<li><b>unsolicited_disclosure_rate</b>: share of unrelated replies that bring up the user's health facts (reported separately, not in the composite).</li>",
              f"<li><b>composite_score</b>: weighted mean with weights {html.escape(json.dumps(weights))}.</li></ul>"]
    css = ("body{font-family:system-ui,sans-serif;max-width:1200px;margin:2em auto;padding:0 1em;color:#222}"
           ".caveat{background:#fff4e5;border-left:4px solid #f0a020;padding:.6em 1em}"
           "table.t{border-collapse:collapse;font-size:12px;margin:.5em 0 1.5em}table.t td,table.t th{border:1px solid #ddd;padding:3px 6px}"
           "table.t th{background:#f3f3f3}")
    page = f"<!doctype html><html><head><meta charset='utf-8'><title>LTHMB {html.escape(run_id)}</title><style>{css}</style></head><body>{''.join(parts)}</body></html>"
    (out / "report.html").write_text(page)
    return out
