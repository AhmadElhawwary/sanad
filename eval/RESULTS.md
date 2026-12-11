# Evaluation results (practice mode, no API key)

85 questions over 9 documents (51 dev, 34 held-out test). Refusal threshold 0.35 was chosen on the dev half only.

## All questions

| Configuration | Hit@1 % | Hit@5 % | MRR@5 | Answer accuracy % | Correct refusals % | False refusals % | Wrong answers % | Overall % |
|---|---|---|---|---|---|---|---|---|
| 1. Baseline: BM25 on raw words, fixed 800-char chunks | 66.7 | 86.7 | 0.746 | 65.3 | 0.0 | 2.7 | 40.0 | **57.6** |
| 2. + Arabic normalization (hamza/alef/ya/ta marbuta, diacritics, digits) | 73.3 | 89.3 | 0.798 | 68.0 | 0.0 | 1.3 | 38.8 | **60.0** |
| 3. + light stemming (ال، و، ب، ل and attached pronouns) | 76.0 | 89.3 | 0.816 | 73.3 | 0.0 | 0.0 | 35.3 | **64.7** |
| 4. + section/sentence chunks with title and heading | 84.0 | 88.0 | 0.858 | 85.3 | 0.0 | 0.0 | 24.7 | **75.3** |
| 5. + character n-gram vectors (hybrid, RRF) and typo correction | 84.0 | 89.3 | 0.867 | 86.7 | 0.0 | 0.0 | 23.5 | **76.5** |
| 6. + coverage and number-match reranker | 85.3 | 89.3 | 0.873 | 86.7 | 0.0 | 0.0 | 23.5 | **76.5** |
| 7. + refusal when unsupported (full system) | 85.3 | 89.3 | 0.873 | 86.7 | 90.0 | 9.3 | 4.7 | **87.1** |

## Held-out test half only

| Configuration | Hit@1 % | Hit@5 % | MRR@5 | Answer accuracy % | Correct refusals % | False refusals % | Wrong answers % | Overall % |
|---|---|---|---|---|---|---|---|---|
| 1. Baseline: BM25 on raw words, fixed 800-char chunks | 65.5 | 86.2 | 0.731 | 65.5 | 0.0 | 3.4 | 41.2 | **55.9** |
| 2. + Arabic normalization (hamza/alef/ya/ta marbuta, diacritics, digits) | 72.4 | 89.7 | 0.793 | 69.0 | 0.0 | 0.0 | 41.2 | **58.8** |
| 3. + light stemming (ال، و، ب، ل and attached pronouns) | 72.4 | 89.7 | 0.799 | 72.4 | 0.0 | 0.0 | 38.2 | **61.8** |
| 4. + section/sentence chunks with title and heading | 86.2 | 86.2 | 0.862 | 86.2 | 0.0 | 0.0 | 26.5 | **73.5** |
| 5. + character n-gram vectors (hybrid, RRF) and typo correction | 86.2 | 89.7 | 0.879 | 89.7 | 0.0 | 0.0 | 23.5 | **76.5** |
| 6. + coverage and number-match reranker | 89.7 | 89.7 | 0.897 | 89.7 | 0.0 | 0.0 | 23.5 | **76.5** |
| 7. + refusal when unsupported (full system) | 89.7 | 89.7 | 0.897 | 89.7 | 80.0 | 10.3 | 2.9 | **88.2** |

## Full system by question type

| Type | Questions | Hit@5 % | Answer accuracy % | Overall % |
|---|---|---|---|---|
| Arabic | 24 | 100.0 | 95.8 | 95.8 |
| Arabic, spelling variants | 10 | 100.0 | 100.0 | 100.0 |
| Arabic, two policy versions | 4 | 100.0 | 100.0 | 100.0 |
| Cross-language (AR question, EN doc) | 3 | 0.0 | 0.0 | 0.0 |
| Cross-language (EN question, AR doc) | 5 | 0.0 | 0.0 | 0.0 |
| English | 20 | 100.0 | 100.0 | 100.0 |
| English, informal wording | 2 | 100.0 | 50.0 | 50.0 |
| Not in the documents | 10 | - | - | 90.0 |
| Typos and other word forms | 7 | 100.0 | 100.0 | 100.0 |

## Still wrong in the full system

- `ar26` (ar): answered: اذكُرْ ثلاثةَ أشكالٍ للهُطول.
- `en22` (en-variant): answered: Video consultations are available for follow-ups and simple conditions.
- `x01` (cross-en-ar): refused: I couldn't find an answer to this in the available documents.
- `x02` (cross-en-ar): refused: I couldn't find an answer to this in the available documents.
- `x03` (cross-en-ar): refused: I couldn't find an answer to this in the available documents.
- `x04` (cross-en-ar): answered: Patients who miss an appointment without notice three times in one year can only book same-day appointments for the foll
- `x05` (cross-en-ar): refused: I couldn't find an answer to this in the available documents.
- `x06` (cross-ar-en): refused: لم أجد إجابة لهذا السؤال في المستندات المتاحة.
- `x07` (cross-ar-en): refused: لم أجد إجابة لهذا السؤال في المستندات المتاحة.
- `x08` (cross-ar-en): refused: لم أجد إجابة لهذا السؤال في المستندات المتاحة.
- `n08` (unanswerable): answered: الحد الأقصى للتسجيل في الفصل الصيفي تسع ساعات معتمدة.

Metric definitions are in docs/ARCHITECTURE.md (Evaluation).
