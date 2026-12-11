"""Answering from retrieved passages, with citations that are checked.

Two answerers share one contract (`Answer`):

* PracticeAnswerer works offline with no API key. It picks the passage
  sentence that best covers the question and returns it verbatim, so it can
  never say anything the documents don't.
* ClaudeAnswerer asks Claude for a written answer plus, for every citation,
  the exact sentence it relied on. Each quote is then checked against the
  passage text; a citation whose quote isn't really there is dropped, and an
  answer left with no valid citation is turned into a refusal.

Both refuse when the passages don't support an answer. Saying "I couldn't
find this" is a feature: a confident wrong answer about a leave policy or a
dose is worse than none.
"""
from __future__ import annotations

import os
import re
from dataclasses import asdict, dataclass, field

from .retrieve import Hit, Retriever, numbers_in
from .textproc import TOKEN_RE, detect_language, normalize, split_sentences

REFUSAL = {
    "ar": "لم أجد إجابة لهذا السؤال في المستندات المتاحة.",
    "en": "I couldn't find an answer to this in the available documents.",
}


@dataclass
class Citation:
    n: int
    chunk_id: int
    doc_id: int
    doc_title: str
    heading: str
    quote: str
    start: int  # offsets of the quote in the document text
    end: int


@dataclass
class Answer:
    answerable: bool
    answer: str
    language: str
    citations: list[Citation] = field(default_factory=list)
    mode: str = "practice"
    reason: str = ""  # why it refused, for the UI and the logs

    def to_dict(self) -> dict:
        return asdict(self)


# --- locating quotes in the original text -------------------------------------------


def _normalized_with_map(text: str) -> tuple[str, list[int]]:
    """Normalize `text` one character at a time, remembering where each output
    character came from, and collapse whitespace. Lets a normalized match be
    mapped back to exact offsets in the original text."""
    out: list[str] = []
    origin: list[int] = []
    prev_space = True
    for i, ch in enumerate(text):
        if ch.isspace():
            if not prev_space:
                out.append(" ")
                origin.append(i)
            prev_space = True
            continue
        for c in normalize(ch):
            out.append(c)
            origin.append(i)
        prev_space = False
    return "".join(out), origin


_PUNCT_EDGE = re.compile(r"^[\s\"'«»“”.,،:;؛!?؟()\[\]-]+|[\s\"'«»“”.,،:;؛!?؟()\[\]-]+$")


def locate_quote(quote: str, text: str) -> tuple[int, int] | None:
    """(start, end) of `quote` inside `text`, ignoring diacritics, letter
    variants, digit scripts and spacing. None if it isn't there."""
    q, _ = _normalized_with_map(_PUNCT_EDGE.sub("", quote))
    if len(q) < 8:
        return None  # too short to prove anything
    t, origin = _normalized_with_map(text)
    pos = t.find(q)
    if pos < 0:
        return None
    start, end = origin[pos], origin[pos + len(q) - 1] + 1
    # Keep marks that belong to the last letter (e.g. a final kasra), and any
    # punctuation the quote itself had at its edges, so the span reads whole.
    while end < len(text) and not text[end].isspace() and normalize(text[end]) == "":
        end += 1
    head = re.match(r"^\W*", quote.strip()).group()
    tail = re.search(r"\W*$", quote.strip()).group()
    for ch in tail:
        if end < len(text) and text[end] == ch:
            end += 1
        else:
            break
    for ch in reversed(head):
        if start > 0 and text[start - 1] == ch:
            start -= 1
        else:
            break
    return start, end


# --- practice (offline) answerer --------------------------------------------------


# Picked by eval/run_eval.py on the dev half of the questions (see eval/RESULTS.md).
DEFAULT_THRESHOLD = 0.35


class PracticeAnswerer:
    """Extractive and deterministic: answers with the best supporting sentence.

    A sentence is scored by how much of the question (IDF-weighted) it covers
    together with the heading and title it sits under. If even the best one
    covers less than `threshold` of the question, or misses a number the
    question asks about, it refuses.
    """

    mode = "practice"

    def __init__(self, retriever: Retriever, threshold: float = DEFAULT_THRESHOLD, refuse: bool = True, passages: int = 4):
        self.retriever = retriever
        self.threshold = float(os.environ.get("SANAD_THRESHOLD", threshold))
        self.refuse = refuse
        self.passages = passages

    def answer(self, question: str, hits: list[Hit]) -> Answer:
        lang = detect_language(question)
        an = self.retriever.config.analyzer
        qnums = numbers_in(question)
        best = None  # (score, coverage, hit, (start, end))
        for rank, hit in enumerate(hits[: self.passages]):
            c = hit.chunk
            title_terms = set(an.terms(c.doc_title))
            heading_terms = set(an.terms(c.heading))
            for s, e in split_sentences(c.text, base_offset=c.start):
                sent = c.text[s - c.start : e - c.start]
                if sent.lstrip().startswith("#") or len(TOKEN_RE.findall(sent)) < 4:
                    continue  # headings and fragments are not answers
                if sent.rstrip().endswith(("?", "؟")):
                    continue  # a question in the document (e.g. a quiz) is not an answer
                terms = set(an.terms(sent))
                # Words that only name the document ("Orbit", "router") show we are in the
                # right document, not that this sentence answers. So coverage is measured
                # on the remaining words, against the sentence and its heading.
                cov = self.retriever.coverage(question, terms | heading_terms, ignore=title_terms)
                if qnums and not qnums <= numbers_in(f"{c.doc_title} {c.heading} {sent}"):
                    cov *= 0.5  # the question names a number (year, model) this passage doesn't have
                own = self.retriever.coverage(question, terms)  # prefer sentences that carry the words themselves
                score = cov + 0.3 * own - 0.03 * rank
                if best is None or score > best[0]:
                    best = (score, cov, hit, (s, e))
        if best is None or (self.refuse and best[1] < self.threshold):
            return Answer(False, REFUSAL[lang], lang, mode=self.mode, reason="no passage covers the question")
        _, cov, hit, (s, e) = best
        c = hit.chunk
        # Drop list markers and bold markers so the answer reads cleanly; the
        # citation still points at the exact characters in the document.
        sent = c.text[s - c.start : e - c.start]
        lead = len(sent) - len(re.sub(r"^\s*(?:[-*•]|[0-9٠-٩]+[.)])?\s*", "", sent))
        s += lead
        quote = c.text[s - c.start : e - c.start]
        cit = Citation(1, c.id, c.doc_id, c.doc_title, c.heading, quote, s, e)
        return Answer(True, quote.replace("**", "").strip(), lang, [cit], mode=self.mode)


# --- Claude answerer ---------------------------------------------------------------

SYSTEM_PROMPT = """You answer questions using only the numbered passages provided.

Rules:
- Use only facts stated in the passages. If they do not contain the answer, set answerable to false.
- Answer in the language of the question ({language_name}), even when the passages are in another language.
- Keep the answer short and direct: one to three sentences.
- For every fact you use, add a citation with the passage number and the exact sentence from that passage, copied word for word in its original language.
- If two passages disagree (for example two versions of a policy), prefer the one that matches what the question asks for, and say which version you used."""


def _schema_models():
    from pydantic import BaseModel, Field

    class QuoteRef(BaseModel):
        passage: int = Field(description="Number of the passage, as shown in [n].")
        quote: str = Field(description="Exact sentence copied from that passage.")

    class GroundedAnswer(BaseModel):
        answerable: bool
        answer: str
        citations: list[QuoteRef]

    class Translation(BaseModel):
        translation: str

    return GroundedAnswer, Translation


class ClaudeAnswerer:
    mode = "claude"

    def __init__(self, client=None, model: str | None = None, effort: str = "medium"):
        if client is None:
            import anthropic

            client = anthropic.Anthropic()
        self.client = client
        self.model = model or os.environ.get("SANAD_MODEL", "claude-opus-5-5")
        self.effort = effort

    def _parse(self, system: str, user: str, schema, max_tokens: int = 4000):
        resp = self.client.beta.messages.parse(
            model=self.model,
            max_tokens=max_tokens,
            system=system,
            messages=[{"role": "user", "content": user}],
            output_format=schema,
            output_config={"effort": self.effort},
            # If a safety classifier declines, retry on the fallback model the API picks.
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
        )
        if resp.stop_reason == "refusal" or resp.parsed_output is None:
            return None
        return resp.parsed_output

    def translate_query(self, question: str) -> str | None:
        """The question in the other language (Arabic <-> English), used as a
        second retrieval query so English questions can find Arabic text."""
        _, Translation = _schema_models()
        target = "English" if detect_language(question) == "ar" else "Modern Standard Arabic"
        out = self._parse(
            f"Translate the user's question into {target}. Keep names, numbers and product codes unchanged.",
            question,
            Translation,
            max_tokens=1000,
        )
        return out.translation if out else None

    def answer(self, question: str, hits: list[Hit]) -> Answer:
        lang = detect_language(question)
        if not hits:
            return Answer(False, REFUSAL[lang], lang, mode=self.mode, reason="no passages retrieved")
        GroundedAnswer, _ = _schema_models()
        passages = "\n\n".join(
            f"[{n}] ({h.chunk.doc_title} / {h.chunk.heading})\n{h.chunk.text}" for n, h in enumerate(hits, 1)
        )
        system = SYSTEM_PROMPT.format(language_name="Arabic" if lang == "ar" else "English")
        out = self._parse(system, f"<passages>\n{passages}\n</passages>\n\nQuestion: {question}", GroundedAnswer)
        if out is None:
            return Answer(False, REFUSAL[lang], lang, mode=self.mode, reason="model declined")
        if not out.answerable:
            return Answer(False, REFUSAL[lang], lang, mode=self.mode, reason="model found no support")
        return self.verify(out.answer, [(c.passage, c.quote) for c in out.citations], hits, lang)

    def verify(self, text: str, refs: list[tuple[int, str]], hits: list[Hit], lang: str) -> Answer:
        """Keep only citations whose quote really is in the cited passage."""
        cits: list[Citation] = []
        for passage, quote in refs:
            if not 1 <= passage <= len(hits):
                continue
            c = hits[passage - 1].chunk
            span = locate_quote(quote, c.text)
            if span is None:
                continue
            s, e = span
            cits.append(Citation(len(cits) + 1, c.id, c.doc_id, c.doc_title, c.heading, c.text[s:e], c.start + s, c.start + e))
        if not cits:
            return Answer(False, REFUSAL[lang], lang, mode=self.mode, reason="answer could not be matched to the documents")
        return Answer(True, text.strip(), lang, cits, mode=self.mode)
