"""Ask a question from the command line.

    python scripts/ask.py "كم يوما مدة الإجازة السنوية؟"
    python scripts/ask.py --docs ./my_pdfs "What is the notice period?"

Uses Claude when ANTHROPIC_API_KEY is set, practice mode otherwise.
"""
import argparse
import json
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

from sanad.ingest import ALLOWED_EXTENSIONS  # noqa: E402
from sanad.pipeline import QAService, choose_mode  # noqa: E402
from sanad.store import Store  # noqa: E402

ROOT = pathlib.Path(__file__).resolve().parent.parent


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("question")
    p.add_argument("--docs", default=str(ROOT / "data" / "corpus"), help="folder of .txt/.md/.pdf/.html files")
    p.add_argument("--json", action="store_true", help="print the full response")
    a = p.parse_args()

    svc = QAService(Store(":memory:"))
    if choose_mode() == "claude":
        from sanad.answer import ClaudeAnswerer
        svc.answerer = ClaudeAnswerer()
    files = [f for f in pathlib.Path(a.docs).iterdir() if f.suffix.lower() in ALLOWED_EXTENSIONS]
    for f in sorted(files):
        svc.add_file(f.name, f.read_bytes())
    out = svc.ask(a.question)
    if a.json:
        print(json.dumps(out, ensure_ascii=False, indent=1))
        return
    print(out["answer"])
    for c in out["citations"]:
        print(f"  [{c['n']}] {c['doc_title']} › {c['heading']}\n      “{c['quote']}”")
    print(f"\n({svc.mode} mode, {len(files)} documents, search {out['timings_ms']['retrieve']} ms)")


if __name__ == "__main__":
    main()
