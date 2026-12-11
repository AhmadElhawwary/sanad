# Sanad: architecture, decisions and results

Sanad (سند, "support" / "chain of sources") answers questions about a set of
Arabic and English documents and shows the exact sentence each answer comes
from. If the documents don't say, it says so instead of guessing.

## How a question is answered

```
upload (.txt .md .pdf .html)
  -> extract text (pypdf, NFKC to undo Arabic presentation forms, cp1256 fallback)
  -> split by heading, then by sentence (max ~700 chars, 1 sentence overlap)
  -> SQLite: documents + chunks (chunks are offsets into the original text)

question
  -> normalize + light stem + typo correction
  -> BM25 over words  ─┐
  -> char n-gram TF-IDF ┴─ reciprocal rank fusion (top 30)
  -> rerank: fused score + IDF-weighted question coverage + number match
  -> top 5 passages
  -> answer
       practice mode: best sentence, refuse if coverage < threshold
       Claude mode:   Claude writes the answer and quotes; every quote is
                      checked against the passage text, unverified ones dropped
  -> answer + citations (doc, heading, quote, exact character offsets)
```

Code map: `sanad/textproc.py` (Arabic handling), `ingest.py` (extraction and
chunking), `store.py` (SQLite), `retrieve.py` (search and reranking),
`answer.py` (both answerers and quote checking), `pipeline.py` (glue),
`api.py` (FastAPI), `static/` (the page, no build step).

## Decisions and trade-offs

**Arabic normalization is the biggest single lever for Arabic text.** The same
word is written many ways: أ إ آ ا, ى/ي, ة/ه, with or without diacritics and
tatweel, Arabic-Indic or Latin digits. PDFs add presentation-form letters.
Everything is folded to one form before indexing and searching, and the bare
hamza ء is kept on purpose (dropping it turned ماء "water" into ما, a stopword).

**A light stemmer, not a full morphological analyser.** It strips ال، و، ف، ب، ل
and common suffixes, and leaves anything containing a digit alone (so "x3" and
"192.168.8.1" survive). A root-based stemmer merges too many unrelated words for
search; a full analyser is a heavy dependency for a small gain here.

**Chunks follow the document's own headings.** Fixed 800-character windows cut
rules in half and mix two policies in one chunk. Section chunks carry the
document title and heading into the index, which is what lets "2025 policy"
find the 2025 document and not the 2024 one. This step alone moved Hit@1 from
76% to 84%.

**Hybrid search without a neural model.** BM25 is exact and explainable; the
character n-gram vectors catch partial words, spelling variants and typos.
They are fused with RRF, which needs no score calibration between the two.
There are no neural embeddings: the build environment could not download a
model, and running with zero downloads keeps the practice mode free and
instant. The honest cost is that offline search matches spelling, not meaning,
so an English question cannot find an Arabic passage (see limits).

**Refusing is a feature.** In practice mode a sentence must cover enough of the
question (IDF-weighted, with heading context) and contain every number or code
the question mentions ("Orbit X3" is not "Orbit X2"). The threshold was picked
on the dev half of the questions only. Wrong answers dropped from 23.5% to 4.7%
for a 9.3% false-refusal rate.

**Claude is not trusted with citations.** In Claude mode the model returns
structured output (answer + passage number + exact quote). Each quote is looked
up in the real passage, ignoring diacritics and spacing, and mapped back to
character offsets. A quote that isn't there is dropped; an answer with no
surviving quote becomes a refusal. Cross-language questions are translated by
Claude first and both versions are searched. The model is `claude-opus-5-5`
(override with `SANAD_MODEL`), effort `medium`, with server-side fallback on
refusals.

**SQLite and an in-memory index.** Fine for thousands of chunks and one
process; the index rebuilds when documents change. For a large corpus the next
step is a persistent vector index and a background ingest queue.

## Evaluation

85 questions over the 9 demo documents (`eval/questions.jsonl`): plain Arabic
and English, Arabic spelling variants, two versions of the same policy, typos,
informal wording, cross-language, and 10 questions the documents can't answer.
They are split by a hash of the id into a dev half (51) and a held-out test
half (34).

Each configuration in the ladder adds one idea, so every gain is measured, not
assumed. Run it with `python eval/run_eval.py`; results go to
`eval/RESULTS.md` and `eval/results.json`.

| Configuration (all 85 questions, practice mode) | Hit@1 | Answer accuracy | Wrong answers | Overall |
|---|---|---|---|---|
| 1. BM25 on raw words, fixed chunks (baseline) | 66.7% | 65.3% | 40.0% | 57.6% |
| 2. + Arabic normalization | 73.3% | 68.0% | 38.8% | 60.0% |
| 3. + light stemming | 76.0% | 73.3% | 35.3% | 64.7% |
| 4. + section chunks with title and heading | 84.0% | 85.3% | 24.7% | 75.3% |
| 5. + n-gram vectors and typo correction | 84.0% | 86.7% | 23.5% | 76.5% |
| 6. + reranker | 85.3% | 86.7% | 23.5% | 76.5% |
| 7. + refusal (full system) | 85.3% | 86.7% | 4.7% | **87.1%** |

On the held-out half only: baseline 55.9%, full system **88.2%** (Hit@1 89.7%,
wrong answers 2.9%). Search takes about 3 ms per question on this corpus.

By type, the full system gets 100% on spelling variants, policy versions,
English and typos, 95.8% on plain Arabic, 90% of the unanswerable questions
refused, and 0% on cross-language (expected offline, see below).

Metrics:
- **Hit@k / MRR@5**: is a passage from the right document in the top k.
- **Answer accuracy**: the answer contains the expected fact *and* cites the right document.
- **Citation support**: the quoted sentence itself contains the expected fact (95.6% in the full system).
- **Correct refusals**: unanswerable questions that were refused.
- **False refusals**: answerable questions that were refused.
- **Wrong answers**: an answer was given and it was wrong, or there was nothing to answer. This is the number to keep low.
- **Overall**: share of all questions handled correctly (answered right or rightly refused).

The test suite includes a quality gate (`tests/test_quality_gate.py`): CI fails
if overall drops below 85%, wrong answers rise above 5%, or the full system
stops beating the baseline by 20 points.

## Known limits (stated plainly)

- **Cross-language needs Claude mode.** Offline there is no shared meaning
  between Arabic and English words, so all 8 cross-language questions fail
  (7 refused, 1 answered wrongly). Claude mode translates the question first.
- **Claude mode has not been run against the live API yet.** It is written
  against the Anthropic SDK and tested with a fake client (valid quotes kept,
  invented quotes dropped, model refusal handled, translation used). Its real
  numbers come from `ANTHROPIC_API_KEY=... python eval/run_eval.py --mode claude`.
- **The test half is not fully blind.** I fixed bugs (the hamza rule, quiz
  questions being picked as answers, a stopword list that dropped "مدة") after
  looking at failures across all questions. Only the refusal threshold was
  tuned strictly on dev.
- **Small, self-written evaluation.** 85 questions over 9 fictional documents
  that I also wrote. Real documents (scanned PDFs, tables, long contracts) will
  score lower. Scanned PDFs need OCR, which is not included.
- **Practice-mode answers are one sentence.** A question whose answer spans two
  sentences gets only the best one; informal English wording scored 50% (1 of 2).
- **Answer accuracy is phrase matching**, not human judgment.

## Questions to be ready for in an interview

- *Why not just use embeddings?* Measured here, Arabic normalization plus
  heading-aware chunks did more than any single retrieval trick. Embeddings
  are the next step and would fix cross-language offline; the eval would show
  whether they help or just cost latency.
- *How do you stop the model from making things up?* Retrieval gives it only 5
  passages; structured output forces passage numbers and verbatim quotes; every
  quote is verified in code; unverifiable answers become refusals.
- *How did you choose the refusal threshold?* A sweep from 0.20 to 0.80 on the
  dev half only (the curve is in `eval/results.json`); 0.35 maximised overall
  accuracy there.
- *What breaks first at scale?* The in-memory index rebuild on every upload and
  SQLite writes from many workers. Fix: persistent index, ingest queue,
  Postgres.
- *Why is ة folded to ه?* Users type both at the end of words; folding loses a
  distinction that almost never changes which passage is relevant.
- *What would you measure next?* Claude mode on the same 85 questions, cost and
  latency per answer, and a second question set written by someone else.
