"""Measure retrieval and answer quality on eval/questions.jsonl.

Runs an "ablation ladder": a deliberately plain baseline, then one
improvement at a time, so each row shows what that step is worth.

    python eval/run_eval.py                 # practice mode, all configs
    python eval/run_eval.py --mode claude   # the full system with Claude (needs ANTHROPIC_API_KEY)

The refusal threshold is tuned on the dev half of the questions only; the
headline numbers are on the held-out test half (and on all questions).

Writes eval/results.json and eval/RESULTS.md.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import pathlib
import statistics
import sys
import time
from dataclasses import replace

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from sanad.answer import ClaudeAnswerer, PracticeAnswerer  # noqa: E402
from sanad.pipeline import QAService  # noqa: E402
from sanad.retrieve import RetrievalConfig  # noqa: E402
from sanad.store import Store  # noqa: E402
from sanad.textproc import normalize  # noqa: E402

CORPUS = ROOT / "data" / "corpus"
QUESTIONS = ROOT / "eval" / "questions.jsonl"

# (name, chunker, retrieval config, refuse)
LADDER = [
    ("1. Baseline: BM25 on raw words, fixed 800-char chunks",
     "fixed", RetrievalConfig(normalize=False, stem=False, context_header=False, ngrams=False, fuzzy=False, rerank=False), False),
    ("2. + Arabic normalization (hamza/alef/ya/ta marbuta, diacritics, digits)",
     "fixed", RetrievalConfig(normalize=True, stem=False, context_header=False, ngrams=False, fuzzy=False, rerank=False), False),
    ("3. + light stemming (ال، و، ب، ل and attached pronouns)",
     "fixed", RetrievalConfig(normalize=True, stem=True, context_header=False, ngrams=False, fuzzy=False, rerank=False), False),
    ("4. + section/sentence chunks with title and heading",
     "section", RetrievalConfig(normalize=True, stem=True, context_header=True, ngrams=False, fuzzy=False, rerank=False), False),
    ("5. + character n-gram vectors (hybrid, RRF) and typo correction",
     "section", RetrievalConfig(normalize=True, stem=True, context_header=True, ngrams=True, fuzzy=True, rerank=False), False),
    ("6. + coverage and number-match reranker",
     "section", RetrievalConfig(), False),
    ("7. + refusal when unsupported (full system)",
     "section", RetrievalConfig(), True),
]


def norm(s: str) -> str:
    return " ".join(normalize(s).split())


def contains_any(text: str, phrases: list[str]) -> bool:
    t = norm(text)
    return any(norm(p) in t for p in phrases)


def split_of(qid: str) -> str:
    return "dev" if int(hashlib.md5(qid.encode()).hexdigest(), 16) % 2 == 0 else "test"


def load_questions() -> list[dict]:
    qs = [json.loads(line) for line in QUESTIONS.read_text(encoding="utf-8").splitlines() if line.strip()]
    for q in qs:
        q["split"] = split_of(q["id"])
    return qs


def build(chunker: str, cfg: RetrievalConfig) -> QAService:
    svc = QAService(Store(":memory:", chunker=chunker), cfg)
    svc.load_folder(CORPUS)
    return svc


def check_gold(svc: QAService, qs: list[dict]) -> None:
    """Every expected phrase must really be in its document, or the eval is wrong."""
    docs = {d["filename"]: svc.store.get_document(d["id"]).text for d in svc.store.list_documents()}
    for q in qs:
        if q["doc"] and not contains_any(docs[q["doc"]], q["answers"]):
            raise SystemExit(f"eval bug: {q['id']} expects {q['answers']} but {q['doc']} doesn't contain it")


def relevant(chunk, q, filenames) -> bool:
    return filenames[chunk.doc_id] == q["doc"] and contains_any(chunk.text, q["answers"])


def score(svc: QAService, qs: list[dict], answerer) -> list[dict]:
    filenames = {d["id"]: d["filename"] for d in svc.store.list_documents()}
    svc.answerer = answerer
    rows = []
    for q in qs:
        t0 = time.perf_counter()
        out = svc.ask(q["question"])
        ms = (time.perf_counter() - t0) * 1000
        row = {"id": q["id"], "type": q["type"], "split": q["split"], "ms": ms, "answerable_gold": bool(q["doc"]),
               "refused": not out["answerable"], "answer": out["answer"]}
        if q["doc"]:
            ranks = [p["rank"] for p in out["passages"]
                     if relevant(svc.store.get_chunk(p["chunk_id"]), q, filenames)]
            first = min(ranks) if ranks else None
            row["hit1"] = first == 1
            row["hit5"] = first is not None and first <= 5
            row["rr"] = 1.0 / first if first else 0.0
            cited_ok = any(filenames[c["doc_id"]] == q["doc"] for c in out["citations"])
            row["correct"] = out["answerable"] and contains_any(out["answer"], q["answers"]) and cited_ok
            # A citation is "supporting" when its quote itself contains the expected fact.
            row["cit_support"] = [filenames[c["doc_id"]] == q["doc"] and contains_any(c["quote"], q["answers"])
                                  for c in out["citations"]]
        else:
            row["correct"] = not out["answerable"]
        rows.append(row)
    return rows


def summarize(rows: list[dict]) -> dict:
    ans = [r for r in rows if r["answerable_gold"]]
    una = [r for r in rows if not r["answerable_gold"]]
    cits = [ok for r in ans for ok in r.get("cit_support", [])]
    pct = lambda xs: round(100 * sum(xs) / len(xs), 1) if xs else None  # noqa: E731
    return {
        "n": len(rows),
        "hit@1": pct([r["hit1"] for r in ans]),
        "hit@5": pct([r["hit5"] for r in ans]),
        "mrr@5": round(statistics.mean(r["rr"] for r in ans), 3) if ans else None,
        "answer_accuracy": pct([r["correct"] for r in ans]),
        "citation_support": pct(cits),
        "false_refusals": pct([r["refused"] for r in ans]),
        "correct_refusals": pct([r["refused"] for r in una]),
        "overall": pct([r["correct"] for r in rows]),
        # The dangerous kind: an answer was given and it was wrong (or there was no answer to give).
        "wrong_answers": pct([(not r["refused"]) and not r["correct"] for r in rows]),
        "p50_ms": round(statistics.median(r["ms"] for r in rows), 1),
    }


def slice_by(rows, key):
    groups = {}
    for r in rows:
        groups.setdefault(key(r), []).append(r)
    return {k: summarize(v) for k, v in sorted(groups.items())}


def tune_threshold(svc: QAService, dev: list[dict]) -> tuple[float, list]:
    """Pick the refusal threshold with the best overall score on dev questions only."""
    curve = []
    for t in [x / 20 for x in range(4, 17)]:  # 0.20 .. 0.80
        s = summarize(score(svc, dev, PracticeAnswerer(svc.retriever, threshold=t)))
        curve.append((t, s["overall"], s["false_refusals"], s["correct_refusals"]))
    best = max(curve, key=lambda c: (c[1], -abs(c[0] - 0.5)))
    return best[0], curve


def kind(t: str) -> str:
    return {"ar-variant": "Arabic, spelling variants", "ar-distractor": "Arabic, two policy versions",
            "en-variant": "English, informal wording", "cross-en-ar": "Cross-language (EN question, AR doc)",
            "cross-ar-en": "Cross-language (AR question, EN doc)", "unanswerable": "Not in the documents",
            "ar": "Arabic", "en": "English", "typo": "Typos and other word forms"}[t]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", choices=["practice", "claude"], default="practice")
    args = ap.parse_args()
    qs = load_questions()
    dev = [q for q in qs if q["split"] == "dev"]
    test = [q for q in qs if q["split"] == "test"]

    full = build("section", RetrievalConfig())
    check_gold(full, qs)
    threshold, curve = tune_threshold(full, dev)

    results = {"questions": len(qs), "dev": len(dev), "test": len(test), "threshold": threshold,
               "threshold_curve_dev": curve, "mode": args.mode, "ladder": []}
    final_rows = None
    if args.mode == "practice":
        for name, chunker, cfg, refuse in LADDER:
            svc = build(chunker, cfg)
            rows = score(svc, qs, PracticeAnswerer(svc.retriever, threshold=threshold, refuse=refuse))
            results["ladder"].append({"config": name, "all": summarize(rows),
                                      "test": summarize([r for r in rows if r["split"] == "test"])})
            final_rows = rows
            print(f"{name}\n   all: {results['ladder'][-1]['all']}")
    else:
        rows = score(full, qs, ClaudeAnswerer())
        results["ladder"].append({"config": "Full system, Claude answers", "all": summarize(rows),
                                  "test": summarize([r for r in rows if r["split"] == "test"])})
        final_rows = rows
    results["by_type"] = slice_by(final_rows, lambda r: kind(r["type"]))
    results["failures"] = [{k: r[k] for k in ("id", "type", "refused", "answer")} for r in final_rows if not r["correct"]]
    out = ROOT / "eval" / ("results.json" if args.mode == "practice" else "results_claude.json")
    out.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    if args.mode == "practice":
        write_markdown(results)
    print(json.dumps(results["by_type"], ensure_ascii=False, indent=1))
    print("threshold", threshold, "failures:", [f["id"] for f in results["failures"]])


def write_markdown(res: dict) -> None:
    def row(name, s):
        return (f"| {name} | {s['hit@1']} | {s['hit@5']} | {s['mrr@5']} | {s['answer_accuracy']} | "
                f"{s['correct_refusals']} | {s['false_refusals']} | {s['wrong_answers']} | **{s['overall']}** |")

    head = ("| Configuration | Hit@1 % | Hit@5 % | MRR@5 | Answer accuracy % | Correct refusals % | "
            "False refusals % | Wrong answers % | Overall % |\n|---|---|---|---|---|---|---|---|---|")
    lines = ["# Evaluation results (practice mode, no API key)", "",
             f"{res['questions']} questions over 9 documents ({res['dev']} dev, {res['test']} held-out test). "
             f"Refusal threshold {res['threshold']} was chosen on the dev half only.", "",
             "## All questions", "", head]
    lines += [row(x["config"], x["all"]) for x in res["ladder"]]
    lines += ["", "## Held-out test half only", "", head]
    lines += [row(x["config"], x["test"]) for x in res["ladder"]]
    lines += ["", "## Full system by question type", "",
              "| Type | Questions | Hit@5 % | Answer accuracy % | Overall % |", "|---|---|---|---|---|"]
    for k, s in res["by_type"].items():
        lines.append(f"| {k} | {s['n']} | {s['hit@5'] if s['hit@5'] is not None else '-'} | "
                     f"{s['answer_accuracy'] if s['answer_accuracy'] is not None else '-'} | {s['overall']} |")
    lines += ["", "## Still wrong in the full system", ""]
    lines += [f"- `{f['id']}` ({f['type']}): {'refused' if f['refused'] else 'answered'}: {f['answer'][:120]}"
              for f in res["failures"]]
    lines += ["", "Metric definitions are in docs/ARCHITECTURE.md (Evaluation)."]
    (ROOT / "eval" / "RESULTS.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
