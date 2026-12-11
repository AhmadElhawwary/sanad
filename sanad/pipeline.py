"""The question-answering service: storage + retrieval + an answerer."""
from __future__ import annotations

import logging
import os
import pathlib
import time

from .answer import Answer, ClaudeAnswerer, PracticeAnswerer
from .ingest import extract_text, guess_title
from .retrieve import RetrievalConfig, Retriever
from .store import Store
from .textproc import detect_language

log = logging.getLogger("sanad")


def choose_mode(requested: str | None = None) -> str:
    """'claude' when asked for and a key is set; 'practice' otherwise."""
    mode = (requested or os.environ.get("SANAD_MODE", "auto")).lower()
    has_key = bool(os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN"))
    if mode == "auto":
        return "claude" if has_key else "practice"
    if mode == "claude" and not has_key:
        log.warning("SANAD_MODE=claude but no ANTHROPIC_API_KEY is set; using practice mode")
        return "practice"
    return mode


class QAService:
    def __init__(self, store: Store, config: RetrievalConfig | None = None, answerer=None, top_k: int = 5):
        self.store = store
        self.retriever = Retriever(store, config)
        self.answerer = answerer or PracticeAnswerer(self.retriever)
        self.top_k = top_k

    @classmethod
    def from_env(cls) -> "QAService":
        store = Store(os.environ.get("SANAD_DB", "sanad.db"))
        svc = cls(store)
        if choose_mode() == "claude":
            svc.answerer = ClaudeAnswerer()
        return svc

    @property
    def mode(self) -> str:
        return self.answerer.mode

    def add_file(self, filename: str, data: bytes) -> tuple[dict, bool]:
        text = extract_text(filename, data)
        doc, created = self.store.add_document(guess_title(text, filename), filename, detect_language(text), text)
        info = next(d for d in self.store.list_documents() if d["id"] == doc.id)
        return info, created

    def load_folder(self, folder: str | pathlib.Path) -> int:
        n = 0
        for p in sorted(pathlib.Path(folder).iterdir()):
            if p.suffix.lower() in {".md", ".txt", ".pdf", ".html", ".htm"}:
                _, created = self.add_file(p.name, p.read_bytes())
                n += created
        return n

    def ask(self, question: str) -> dict:
        t0 = time.perf_counter()
        extra = []
        translate = getattr(self.answerer, "translate_query", None)
        if translate is not None:
            # Search in both languages: an English question can then find an Arabic passage.
            try:
                tr = translate(question)
                if tr:
                    extra.append(tr)
            except Exception:  # retrieval still works in the question's own language
                log.exception("query translation failed")
        hits = self.retriever.search(question, top_k=self.top_k, extra_queries=extra)
        t1 = time.perf_counter()
        answer: Answer = self.answerer.answer(question, hits)
        t2 = time.perf_counter()
        out = answer.to_dict()
        out["question"] = question
        out["queries"] = [question, *extra]
        out["passages"] = [
            {
                "rank": n,
                "chunk_id": h.chunk.id,
                "doc_id": h.chunk.doc_id,
                "doc_title": h.chunk.doc_title,
                "heading": h.chunk.heading,
                "text": h.chunk.text,
                "start": h.chunk.start,
                "score": round(h.score, 4),
                "signals": h.signals,
            }
            for n, h in enumerate(hits, 1)
        ]
        out["timings_ms"] = {"retrieve": round((t1 - t0) * 1000, 1), "answer": round((t2 - t1) * 1000, 1)}
        log.info(
            "ask lang=%s answerable=%s citations=%d retrieve_ms=%.1f answer_ms=%.1f",
            answer.language, answer.answerable, len(answer.citations), (t1 - t0) * 1000, (t2 - t1) * 1000,
        )
        return out
