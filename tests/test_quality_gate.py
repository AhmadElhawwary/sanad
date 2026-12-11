"""Fails the build if answer quality drops: the eval is part of the test suite."""
import importlib.util
import pathlib

ROOT = pathlib.Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("run_eval", ROOT / "eval" / "run_eval.py")
run_eval = importlib.util.module_from_spec(spec)
spec.loader.exec_module(run_eval)


def test_eval_gold_answers_exist_in_their_documents():
    svc = run_eval.build("section", run_eval.RetrievalConfig())
    run_eval.check_gold(svc, run_eval.load_questions())  # raises on a broken question


def test_full_system_beats_baseline_and_stays_above_the_bar():
    qs = run_eval.load_questions()
    _, chunker, cfg, _ = run_eval.LADDER[0]
    base = run_eval.build(chunker, cfg)
    base_s = run_eval.summarize(run_eval.score(base, qs, run_eval.PracticeAnswerer(base.retriever, refuse=False)))
    full = run_eval.build("section", run_eval.RetrievalConfig())
    full_s = run_eval.summarize(run_eval.score(full, qs, run_eval.PracticeAnswerer(full.retriever, threshold=0.35)))
    assert full_s["overall"] >= 85.0, full_s
    assert full_s["wrong_answers"] <= 5.0, full_s
    assert full_s["overall"] >= base_s["overall"] + 20, (base_s, full_s)
