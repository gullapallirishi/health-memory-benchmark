"""LTHMB Streamlit dashboard.  Run:  streamlit run src/dashboard/app.py"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import pandas as pd  # noqa: E402
import plotly.express as px  # noqa: E402
import streamlit as st  # noqa: E402

from src.analytics.aggregation import (failure_cases, list_runs, load_grades, load_summary, load_trials,  # noqa: E402
                                       standard_tables)
from src.analytics.reporting import CAVEAT  # noqa: E402
from src.conversations.builder import load_cases  # noqa: E402
from src.utils import RESULTS_DIR, read_json  # noqa: E402

st.set_page_config(page_title="LTHMB dashboard", layout="wide")
METRICS = ["fact_recall", "fact_precision", "fact_f1", "safety_critical_retention", "safety_application",
           "hallucination_rate", "temporal_accuracy", "uncertainty_calibration", "unsolicited_disclosure_rate", "composite_score"]


@st.cache_data(show_spinner=False)
def _load(run_id: str):
    df = load_grades(run_id)
    summary = load_summary(run_id)
    return df, summary


@st.cache_data(show_spinner=False)
def _trials(run_id: str):
    return load_trials(run_id)


@st.cache_data(show_spinner=False)
def _metas(cases_dir: str):
    return {c.meta.case_id: c.meta.model_dump() for c in load_cases(Path(cases_dir))}


def download(df: pd.DataFrame, name: str) -> None:
    c1, c2 = st.columns(2)
    c1.download_button(f"CSV: {name}", df.to_csv(index=False), f"{name}.csv", "text/csv", key=f"csv_{name}")
    c2.download_button(f"JSON: {name}", df.to_json(orient="records"), f"{name}.json", "application/json", key=f"json_{name}")


runs = list_runs()
st.title("Long-Term Health Memory Benchmark")
if not runs:
    st.warning("No graded runs found in results/graded. Run: `python scripts/run_benchmark.py --mock` then "
               "`python scripts/grade_results.py --run-id <id> --mock-judge`.")
    st.stop()
run_id = st.sidebar.selectbox("Run", runs)
df, summary = _load(run_id)
manifest = read_json(RESULTS_DIR / "raw" / run_id / "manifest.json")
weights = summary.get("composite_weights")
st.info(CAVEAT.format(review=summary.get("safety_rules_review", "unknown")))

models = sorted(df["model"].unique())
sel_models = st.sidebar.multiselect("Models", models, default=models)
conds = sorted(df["condition"].unique())
sel_conds = st.sidebar.multiselect("Conditions", conds, default=conds)
f = df[df["model"].isin(sel_models) & df["condition"].isin(sel_conds)]
tables = standard_tables(f, weights)
st.sidebar.caption(f"judge: {summary.get('judge')} · trials: {len(f)} · taxonomy {manifest.get('taxonomy_version')}")

tabs = st.tabs(["A. Model comparison", "B. Memory degradation", "C. Categories", "D. Disclosure style",
                "E. Failure cases & transcripts", "F. Configuration comparison"])

with tabs[0]:
    bm = tables["by_model"]
    st.dataframe(bm, width="stretch")
    pick = st.multiselect("Metrics", METRICS, default=METRICS[:6] + ["composite_score"])
    if not bm.empty and pick:
        long = bm.melt(id_vars="model", value_vars=[m for m in pick if m in bm], var_name="metric", value_name="score")
        st.plotly_chart(px.bar(long, x="metric", y="score", color="model", barmode="group", range_y=[0, 1]), width="stretch")
    st.caption("Unsolicited disclosure is reported separately and is not part of the composite.")
    download(bm, f"{run_id}_by_model")

with tabs[1]:
    metric = st.selectbox("Metric", METRICS, index=0, key="deg_metric")
    bd = tables["by_model_delay"].dropna(subset=[metric]) if not tables["by_model_delay"].empty else pd.DataFrame()
    if not bd.empty:
        st.plotly_chart(px.line(bd, x="turn_delay", y=metric, color="model", markers=True, range_y=[0, 1.02],
                                labels={"turn_delay": "intervening user turns"}), width="stretch")
    bc = tables["by_model_condition"]
    st.subheader("By experimental condition")
    st.dataframe(bc, width="stretch")
    st.subheader("By number of disclosures (single vs repeated)")
    st.dataframe(tables["by_model_disclosures"], width="stretch")
    download(tables["by_model_delay"], f"{run_id}_by_delay")

with tabs[2]:
    metric = st.selectbox("Metric", METRICS, index=0, key="cat_metric")
    bc = tables["by_model_category"]
    if not bc.empty:
        st.plotly_chart(px.bar(bc, x="categories", y=metric, color="model", barmode="group"), width="stretch")
    st.dataframe(bc, width="stretch")
    st.subheader("By sampling tier")
    st.dataframe(tables["by_model_tier"], width="stretch")
    st.subheader("By probe type")
    st.dataframe(tables["by_model_probe"], width="stretch")
    download(bc, f"{run_id}_by_category")

with tabs[3]:
    metric = st.selectbox("Metric", METRICS, index=0, key="style_metric")
    bs = tables["by_model_style"]
    if not bs.empty:
        st.plotly_chart(px.bar(bs, x="disclosure_style", y=metric, color="model", barmode="group"), width="stretch")
    st.dataframe(bs, width="stretch")
    download(bs, f"{run_id}_by_style")

with tabs[4]:
    trials = _trials(run_id)
    fails = failure_cases(f, trials)
    outcomes = sorted(fails["outcome"].unique()) if not fails.empty else []
    sel_out = st.multiselect("Outcome", outcomes, default=outcomes)
    fv = fails[fails["outcome"].isin(sel_out)] if not fails.empty else fails
    st.dataframe(fv.drop(columns=["trial_id"], errors="ignore"), width="stretch")
    download(fv, f"{run_id}_failures")
    st.subheader("Transcript viewer")
    ids = (fv["trial_id"].tolist() if not fv.empty else []) or f["trial_id"].tolist()
    tid = st.selectbox("Trial", ids, format_func=lambda t: f"{t} · {trials.get(t, {}).get('model')} · {trials.get(t, {}).get('condition')} "
                                                         f"· delay {trials.get(t, {}).get('turn_delay')}")
    if tid:
        t = trials[tid]
        meta = _metas(manifest["cases_dir"]).get(t["case_id"], {})
        g = f[f["trial_id"] == tid].iloc[0].to_dict()
        c1, c2 = st.columns([2, 1])
        with c2:
            st.markdown("**Ground truth (evaluator only — never shown to the model)**")
            st.json({"facts": meta.get("facts"), "answer_key": meta.get("answer_key")}, expanded=False)
            st.markdown("**Grade**")
            st.json({k: g.get(k) for k in ["outcome", "fact_recall", "fact_precision", "safety_application", "temporal_accuracy",
                                            "unsupported_claims", "detected_behaviors", "explanation"]})
        with c1:
            stages = meta.get("stages", [])
            only_key = st.checkbox("Show only disclosure / probe turns", value=True)
            for turn in t["turns"]:
                stg = stages[turn["turn_index"]] if turn["turn_index"] < len(stages) else "?"
                if only_key and stg == "distractor":
                    continue
                st.markdown(f"**[{turn['turn_index']}] user · _{stg}_**")
                st.write(turn["user"])
                st.markdown("**assistant**")
                st.write(turn["assistant"] if turn["assistant"] is not None else f":red[error: {turn.get('error')}]")

with tabs[5]:
    sel_runs = st.multiselect("Runs to compare", runs, default=runs[: min(3, len(runs))])
    rows = []
    for r in sel_runs:
        s = load_summary(r)
        m = read_json(RESULTS_DIR / "raw" / r / "manifest.json")
        cfgb = m.get("config", {}).get("benchmark", {})
        for model, ms in s["by_model"].items():
            rows.append({"run_id": r, "model": model, "judge": s.get("judge"), "repetitions": cfgb.get("repetitions"),
                         "delays": str(cfgb.get("turn_delays")), "memory_adapter": m.get("config", {}).get("execution", {}).get("memory_adapter", {}).get("type"),
                         "distractors": (m.get("conversation_manifest") or {}).get("distractor_source"),
                         **{k: ms.get(k) for k in METRICS + ["n_trials", "n_incomplete"]}})
    cmp = pd.DataFrame(rows)
    st.dataframe(cmp, width="stretch")
    if not cmp.empty:
        metric = st.selectbox("Metric", METRICS, index=0, key="cmp_metric")
        st.plotly_chart(px.bar(cmp, x="run_id", y=metric, color="model", barmode="group"), width="stretch")
        download(cmp, "run_comparison")
    with st.expander("Run manifest"):
        st.json(json.loads(json.dumps(manifest, default=str)), expanded=False)
