# Sanad (سند): grounded Q&A over Arabic and English documents

Upload policies, manuals or course notes in Arabic or English and ask questions
in either language. Every answer quotes the exact sentence it comes from, and a
click opens the document with that sentence highlighted. When the documents
don't contain the answer, Sanad says so instead of guessing.

- **Arabic-aware search**: hamza and alef forms, ى/ي, ة/ه, diacritics, tatweel and
  Arabic-Indic digits are normalized, words are lightly stemmed, typos are corrected.
- **Hybrid retrieval**: BM25 plus character n-gram vectors, fused with RRF and reranked.
- **Cited answers you can check**: quotes are verified against the source text in code.
- **Two modes**: practice mode works offline with no API key and no cost; set
  `ANTHROPIC_API_KEY` and Claude writes the answers (and handles questions in one
  language about documents in the other).
- **Measured**: 85-question evaluation with an ablation ladder. Overall accuracy
  57.6% for plain BM25 → **87.1%** for the full system (88.2% on the held-out half),
  with wrong answers down from 40% to 4.7%. Details and limits in
  [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## Run it

```bash
pip install -r requirements.txt
uvicorn sanad.api:create_app --factory --port 8000
# open http://127.0.0.1:8000  (nine demo documents are loaded on first start)
```

With Claude: `export ANTHROPIC_API_KEY=...` before starting. With Docker:
`docker compose up --build`.

From the command line:

```bash
python scripts/ask.py "كم يوما مدة الإجازة السنوية؟"
python scripts/ask.py --docs ./my_documents "What is the notice period?"
```

## API

| Method | Path | What it does |
|---|---|---|
| POST | `/api/ask` | `{"question": "..."}` → answer, citations (doc, heading, quote, offsets), passages, timings |
| GET | `/api/documents` | list documents |
| POST | `/api/documents` | upload a file (`file` form field; .txt .md .pdf .html, up to 5 MB) |
| GET | `/api/documents/{id}` | one document with its full text |
| DELETE | `/api/documents/{id}` | remove a document |
| GET | `/api/info` | mode, counts |
| GET | `/healthz` | health check |

Interactive docs at `/api/docs`. Errors always look like
`{"error": {"code": "...", "message": "..."}}`, and every response has an
`X-Request-ID` that matches the JSON log line.

## Tests

```bash
pip install -r requirements-dev.txt
pytest -q tests                  # 45 tests: text handling, search, answers, API, quality gate
python eval/run_eval.py          # full evaluation → eval/RESULTS.md

# end to end, against a running server
cd e2e && npm install && BASE_URL=http://127.0.0.1:8000 node ui_flow.mjs   # 21 checks in jsdom
BASE_URL=http://127.0.0.1:8000 pytest e2e/test_browser.py                  # Chromium (Playwright)
```

The jsdom test drives the real page: asks Arabic and English questions, opens a
citation and checks the highlighted sentence, checks a refusal, uploads a
document, asks about it, uploads it again (no duplicate), tries an unsupported
file, removes it and checks it is no longer cited. CI runs all of it plus a
Docker build.

## Configuration

| Variable | Default | |
|---|---|---|
| `ANTHROPIC_API_KEY` | unset | set it to use Claude |
| `SANAD_MODEL` | `claude-opus-5-5` | Claude model |
| `SANAD_DB` | `sanad.db` | SQLite file |
| `SANAD_SEED_DEMO` | `1` | load the demo documents into an empty database |
| `SANAD_MAX_UPLOAD_MB` | `5` | upload size limit |
| `SANAD_THRESHOLD` | `0.35` | practice-mode refusal threshold |

The demo documents in `data/corpus/` are fictional and written for this project.
