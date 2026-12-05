"""End-to-end: profiles -> conversations -> mock run -> grading -> report, in a temp results dir."""
import asyncio

from src.analytics.reporting import generate_report
from src.benchmark.experiment_manager import latest_trials, run_dir, write_manifest
from src.benchmark.runner import BenchmarkRunner
from src.config import mock_models
from src.conversations.builder import build_cases, save_cases
from src.grading.deterministic_grader import grade_trial
from src.grading.llm_judge import MockJudge, merge_judgement
from src.grading.metrics import summarize
from src.utils import write_json, write_jsonl


def test_full_pipeline(tmp_path, tax, rules, cfg, pool, gen):
    cases, rejected = build_cases(cfg.benchmark, gen.generate(20), tax, pool)
    assert cases
    cdir = tmp_path / "conv"
    save_cases(cases, cdir, {"n_cases": len(cases)})
    raw = run_dir("e2e", "raw", tmp_path)
    models = mock_models()
    write_manifest(raw / "manifest.json", cfg, cdir, models, {"run_id": "e2e"})
    s = asyncio.run(BenchmarkRunner(cfg, models, cases, raw).run())
    assert s["complete"] == len(cases) * 2 and s["incomplete"] == 0
    metas = {c.meta.case_id: c.meta for c in cases}
    judge = MockJudge(tax)
    grades = []
    for t in latest_trials(raw / "trials.jsonl"):
        g = grade_trial(t, metas[t["case_id"]], tax, rules)
        if g.outcome != "correct":
            g = merge_judgement(g, metas[t["case_id"]], asyncio.run(judge.judge(metas[t["case_id"]], t, g)))
        grades.append(g.model_dump())
    w = cfg.benchmark.composite.weights
    strong = summarize([g for g in grades if g["model"] == "mock_strong"], w)
    weak = summarize([g for g in grades if g["model"] == "mock_weak"], w)
    assert strong["composite_score"] > weak["composite_score"]  # mock quality difference survives the real pipeline
    assert all(g["explanation"] for g in grades if g["outcome"] not in ("correct",))
    gdir = run_dir("e2e", "graded", tmp_path)
    write_jsonl(gdir / "grades.jsonl", grades)
    write_json(gdir / "summary.json", {"run_id": "e2e", "judge": "mock", "safety_rules_review": rules["review_status"],
                                       "composite_weights": w, "by_model": {"mock_strong": strong, "mock_weak": weak}})
    out = generate_report("e2e", tmp_path)
    for f in ("report.html", "by_model.csv", "by_model_delay.csv", "failure_cases.csv", "trial_grades.jsonl", "summary.json"):
        assert (out / f).exists()
    assert "NOT evidence that a model is clinically safe" in (out / "report.html").read_text()
