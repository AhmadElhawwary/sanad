"""SQLite storage for documents and chunk boundaries.

The search index itself lives in memory and is rebuilt from here (see
index.py); SQLite is the source of truth. One file, no server, and it survives
restarts.
"""
from __future__ import annotations

import hashlib
import sqlite3
import threading
from dataclasses import dataclass
from datetime import datetime, timezone

from .ingest import Chunk, chunk_by_section, chunk_fixed

SCHEMA = """
CREATE TABLE IF NOT EXISTS documents (
    id INTEGER PRIMARY KEY,
    title TEXT NOT NULL,
    filename TEXT NOT NULL,
    language TEXT NOT NULL,
    text TEXT NOT NULL,
    sha256 TEXT NOT NULL UNIQUE,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS chunks (
    id INTEGER PRIMARY KEY,
    doc_id INTEGER NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    idx INTEGER NOT NULL,
    start INTEGER NOT NULL,
    "end" INTEGER NOT NULL,
    heading TEXT NOT NULL,
    UNIQUE (doc_id, idx)
);
"""


@dataclass(frozen=True)
class Document:
    id: int
    title: str
    filename: str
    language: str
    text: str
    created_at: str


@dataclass(frozen=True)
class StoredChunk:
    id: int
    doc_id: int
    idx: int
    start: int
    end: int
    heading: str
    text: str
    doc_title: str
    doc_language: str


class Store:
    def __init__(self, path: str = ":memory:", chunker: str = "section"):
        self.path = path
        self.chunker = chunker
        self._lock = threading.Lock()
        self._db = sqlite3.connect(path, check_same_thread=False)
        self._db.execute("PRAGMA foreign_keys = ON")
        self._db.executescript(SCHEMA)
        self.version = 0  # bumped on every change so the index knows to rebuild

    def _chunks_for(self, text: str) -> list[Chunk]:
        return chunk_fixed(text) if self.chunker == "fixed" else chunk_by_section(text)

    def add_document(self, title: str, filename: str, language: str, text: str) -> tuple[Document, bool]:
        """Returns (document, created). Uploading the same text twice is a no-op."""
        digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
        with self._lock:
            row = self._db.execute("SELECT id FROM documents WHERE sha256 = ?", (digest,)).fetchone()
            if row:
                return self._get(row[0]), False
            now = datetime.now(timezone.utc).isoformat(timespec="seconds")
            with self._db:
                cur = self._db.execute(
                    "INSERT INTO documents (title, filename, language, text, sha256, created_at) VALUES (?,?,?,?,?,?)",
                    (title, filename, language, text, digest, now),
                )
                doc_id = cur.lastrowid
                self._db.executemany(
                    'INSERT INTO chunks (doc_id, idx, start, "end", heading) VALUES (?,?,?,?,?)',
                    [(doc_id, c.idx, c.start, c.end, c.heading) for c in self._chunks_for(text)],
                )
            self.version += 1
            return self._get(doc_id), True

    def delete_document(self, doc_id: int) -> bool:
        with self._lock, self._db:
            n = self._db.execute("DELETE FROM documents WHERE id = ?", (doc_id,)).rowcount
            if n:
                self.version += 1
            return bool(n)

    def _get(self, doc_id: int) -> Document | None:
        r = self._db.execute(
            "SELECT id, title, filename, language, text, created_at FROM documents WHERE id = ?", (doc_id,)
        ).fetchone()
        return Document(*r) if r else None

    def get_document(self, doc_id: int) -> Document | None:
        with self._lock:
            return self._get(doc_id)

    def list_documents(self) -> list[dict]:
        with self._lock:
            rows = self._db.execute(
                "SELECT d.id, d.title, d.filename, d.language, d.created_at, length(d.text), "
                "(SELECT count(*) FROM chunks c WHERE c.doc_id = d.id) FROM documents d ORDER BY d.id"
            ).fetchall()
        keys = ("id", "title", "filename", "language", "created_at", "chars", "chunks")
        return [dict(zip(keys, r)) for r in rows]

    def all_chunks(self) -> list[StoredChunk]:
        with self._lock:
            rows = self._db.execute(
                'SELECT c.id, c.doc_id, c.idx, c.start, c."end", c.heading, d.text, d.title, d.language '
                "FROM chunks c JOIN documents d ON d.id = c.doc_id ORDER BY c.doc_id, c.idx"
            ).fetchall()
        return [StoredChunk(r[0], r[1], r[2], r[3], r[4], r[5], r[6][r[3]:r[4]], r[7], r[8]) for r in rows]

    def get_chunk(self, chunk_id: int) -> StoredChunk | None:
        with self._lock:
            r = self._db.execute(
                'SELECT c.id, c.doc_id, c.idx, c.start, c."end", c.heading, d.text, d.title, d.language '
                "FROM chunks c JOIN documents d ON d.id = c.doc_id WHERE c.id = ?",
                (chunk_id,),
            ).fetchone()
        return StoredChunk(r[0], r[1], r[2], r[3], r[4], r[5], r[6][r[3]:r[4]], r[7], r[8]) if r else None
