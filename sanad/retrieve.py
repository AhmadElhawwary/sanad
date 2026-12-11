"""Hybrid retrieval: BM25 over analyzed words + character n-gram vectors,
fused with Reciprocal Rank Fusion, then a light reranker.

Every stage can be switched off through RetrievalConfig, which is how the
evaluation measures what each one adds.
"""
from __future__ import annotations

import math
import threading
from collections import Counter, defaultdict
from dataclasses import dataclass, field

from .store import Store, StoredChunk
from .textproc import Analyzer, char_ngrams, normalize, TOKEN_RE


@dataclass(frozen=True)
class RetrievalConfig:
    normalize: bool = True      # Arabic letter folding, diacritics, digits
    stem: bool = True           # light prefix/suffix stripping
    context_header: bool = True  # index each chunk with its document title + heading
    ngrams: bool = True         # character n-gram vectors alongside BM25
    fuzzy: bool = True          # correct question words that appear nowhere in the documents
    rerank: bool = True         # coverage / number-match reranker over the top candidates
    candidates: int = 30
    rrf_k: int = 60

    @property
    def analyzer(self) -> Analyzer:
        return Analyzer(normalize=self.normalize, stem=self.stem)


@dataclass
class Hit:
    chunk: StoredChunk
    score: float
    signals: dict = field(default_factory=dict)


class BM25:
    def __init__(self, docs: list[list[str]], k1: float = 1.5, b: float = 0.75):
        self.k1, self.b = k1, b
        self.n = len(docs)
        self.lens = [len(d) for d in docs]
        self.avg = (sum(self.lens) / self.n) if self.n else 0.0
        self.postings: dict[str, list[tuple[int, int]]] = defaultdict(list)
        for i, d in enumerate(docs):
            for term, tf in Counter(d).items():
                self.postings[term].append((i, tf))
        self.idf = {t: math.log(1 + (self.n - len(p) + 0.5) / (len(p) + 0.5)) for t, p in self.postings.items()}

    def search(self, query: list[str]) -> dict[int, float]:
        scores: dict[int, float] = defaultdict(float)
        for term in set(query):
            idf = self.idf.get(term)
            if idf is None:
                continue
            for i, tf in self.postings[term]:
                denom = tf + self.k1 * (1 - self.b + self.b * self.lens[i] / (self.avg or 1))
                scores[i] += idf * tf * (self.k1 + 1) / denom
        return scores


class NgramVectors:
    """TF-IDF over character n-grams, cosine similarity via an inverted index.

    This is "fuzzy lexical" matching, not semantic: it forgives spelling and
    morphology, but it cannot match a question to a passage in another
    language. That needs a multilingual embedding model or query translation
    (Claude mode does the latter).
    """

    def __init__(self, texts: list[str]):
        grams = [Counter(char_ngrams(t)) for t in texts]
        n = len(texts)
        df = Counter(g for c in grams for g in c)
        self.idf = {g: math.log((1 + n) / (1 + d)) + 1 for g, d in df.items()}
        self.postings: dict[str, list[tuple[int, float]]] = defaultdict(list)
        for i, c in enumerate(grams):
            vec = {g: (1 + math.log(tf)) * self.idf[g] for g, tf in c.items()}
            norm = math.sqrt(sum(v * v for v in vec.values())) or 1.0
            for g, v in vec.items():
                self.postings[g].append((i, v / norm))

    def search(self, text: str) -> dict[int, float]:
        c = Counter(char_ngrams(text))
        q = {g: (1 + math.log(tf)) * self.idf[g] for g, tf in c.items() if g in self.idf}
        norm = math.sqrt(sum(v * v for v in q.values())) or 1.0
        scores: dict[int, float] = defaultdict(float)
        for g, v in q.items():
            for i, w in self.postings[g]:
                scores[i] += (v / norm) * w
        return scores


def numbers_in(text: str) -> set[str]:
    """Numbers and codes with digits (years, "x2", "3.5") in the text."""
    return {t for t in TOKEN_RE.findall(normalize(text)) if any(ch.isdigit() for ch in t)}


def edit_distance_at_most(a: str, b: str, k: int) -> bool:
    """True if Levenshtein(a, b) <= k (banded, so cheap for small k)."""
    if abs(len(a) - len(b)) > k:
        return False
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i] + [0] * len(b)
        lo, hi = max(1, i - k), min(len(b), i + k)
        if lo > 1:
            cur[lo - 1] = k + 1
        for j in range(lo, hi + 1):
            cur[j] = min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != b[j - 1]))
        if hi < len(b):
            cur[hi + 1 :] = [k + 1] * (len(b) - hi)
        if min(cur) > k:
            return False
        prev = cur
    return prev[len(b)] <= k


class Retriever:
    def __init__(self, store: Store, config: RetrievalConfig | None = None):
        self.store = store
        self.config = config or RetrievalConfig()
        self._lock = threading.Lock()
        self._built_version = -1
        self.chunks: list[StoredChunk] = []

    # -- index ------------------------------------------------------------------
    def index_text(self, c: StoredChunk) -> str:
        if self.config.context_header:
            return f"{c.doc_title}\n{c.heading}\n{c.text}"
        return c.text

    def _ensure_index(self) -> None:
        if self._built_version == self.store.version:
            return
        with self._lock:
            if self._built_version == self.store.version:
                return
            version = self.store.version
            chunks = self.store.all_chunks()
            a = self.config.analyzer
            texts = [self.index_text(c) for c in chunks]
            self.bm25 = BM25([a.terms(t) for t in texts])
            self.ngrams = NgramVectors(texts) if self.config.ngrams else None
            self.chunk_terms = [set(a.terms(t)) for t in texts]
            self.chunk_numbers = [numbers_in(t) for t in texts]
            self._vocab_by_len: dict[int, list[str]] = defaultdict(list)
            for term in self.bm25.idf:
                self._vocab_by_len[len(term)].append(term)
            self.chunks = chunks
            self._built_version = version

    def correct(self, terms: list[str]) -> list[str]:
        """Replace question words found nowhere in the documents with the closest
        word that is there ("waranty" -> "warranty", "المكتبه" already matches).
        Only for words of 4+ letters, one edit (two for 8+), and never numbers."""
        if not self.config.fuzzy:
            return terms
        out = []
        for t in terms:
            if t in self.bm25.idf or len(t) < 4 or any(ch.isdigit() for ch in t):
                out.append(t)
                continue
            k = 2 if len(t) >= 8 else 1
            best = None
            for v in self._vocab_by_len.get(len(t) - 1, []) + self._vocab_by_len.get(len(t), []) + \
                    self._vocab_by_len.get(len(t) + 1, []) + (self._vocab_by_len.get(len(t) + 2, []) if k == 2 else []) + \
                    (self._vocab_by_len.get(len(t) - 2, []) if k == 2 else []):
                if v[0] == t[0] and edit_distance_at_most(t, v, k):
                    if best is None or self.bm25.idf[v] < self.bm25.idf[best]:
                        best = v  # prefer the more common word on ties
            out.append(best or t)
        return out

    def idf(self, term: str) -> float:
        self._ensure_index()
        return self.bm25.idf.get(term, 0.0)

    # -- search -----------------------------------------------------------------
    def search(self, question: str, top_k: int = 5, extra_queries: list[str] | None = None) -> list[Hit]:
        """Top chunks for `question`. `extra_queries` (e.g. a translation of
        the question) are searched too and fused into the same ranking."""
        self._ensure_index()
        if not self.chunks:
            return []
        cfg = self.config
        queries = [question] + list(extra_queries or [])
        fused: dict[int, float] = defaultdict(float)
        signals: dict[int, dict] = defaultdict(dict)
        for q in queries:
            rankings = {"bm25": self.bm25.search(self.correct(cfg.analyzer.terms(q)))}
            if self.ngrams is not None:
                rankings["ngram"] = self.ngrams.search(q)
            for name, scores in rankings.items():
                ranked = sorted(scores.items(), key=lambda kv: -kv[1])[: cfg.candidates]
                for rank, (i, s) in enumerate(ranked):
                    fused[i] += 1.0 / (cfg.rrf_k + rank + 1)
                    signals[i][name] = max(signals[i].get(name, 0.0), round(s, 4))
        order = sorted(fused, key=lambda i: -fused[i])[: cfg.candidates]
        top = max(fused.values()) if fused else 1.0
        hits = [Hit(self.chunks[i], fused[i] / top, {**signals[i], "rrf": round(fused[i], 5)}) for i in order]
        if cfg.rerank:
            hits = self._rerank(queries, hits, order)
        return hits[:top_k]

    def coverage(self, question: str, term_set: set[str], ignore: set[str] | None = None) -> float:
        """Share of the question's meaningful terms (IDF-weighted) found in term_set.

        Terms in `ignore` are left out of the sum, unless that would leave nothing."""
        self._ensure_index()
        terms = set(self.correct(self.config.analyzer.content_terms(question)))
        if ignore and terms - ignore:
            terms -= ignore
        if not terms:
            return 0.0
        # A question word that appears nowhere in the documents gets the highest
        # IDF there is (BM25's value for a term in zero chunks): it is strong
        # evidence that the documents don't talk about what was asked.
        unseen = math.log(1 + (self.bm25.n + 0.5) / 0.5)
        weights = {t: self.bm25.idf.get(t, unseen) for t in terms}
        return sum(w for t, w in weights.items() if t in term_set) / sum(weights.values())

    def _rerank(self, queries: list[str], hits: list[Hit], order: list[int]) -> list[Hit]:
        """Reorder candidates by how much of the question they actually contain.

        Fusion rewards chunks that rank well for *some* query words. The
        reranker asks a stricter question: does this chunk contain most of
        the important words, and the same numbers (years, model numbers)?
        That is what separates the 2025 travel policy from the 2024 one.
        """
        rescored = []
        for hit, i in zip(hits, order):
            cov = max(self.coverage(q, self.chunk_terms[i]) for q in queries)
            qnums = set().union(*(numbers_in(q) for q in queries))
            num = 0.0
            if qnums:
                num = 0.25 if qnums <= self.chunk_numbers[i] else (-0.25 if not (qnums & self.chunk_numbers[i]) else 0.0)
            score = 0.5 * hit.score + cov + num
            hit.signals.update(coverage=round(cov, 3), number_match=num)
            rescored.append(Hit(hit.chunk, score, hit.signals))
        rescored.sort(key=lambda h: -h.score)
        return rescored
