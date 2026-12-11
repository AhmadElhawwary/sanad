"""Turning files into documents and documents into chunks.

A chunk never copies text: it is a (start, end) range in the document's text,
plus the heading it sits under. Citations therefore always point at the exact
characters the user uploaded.
"""
from __future__ import annotations

import html
import io
import re
from dataclasses import dataclass

from .textproc import clean_extracted, split_sentences

ALLOWED_EXTENSIONS = {".txt", ".md", ".pdf", ".html", ".htm"}


class UnsupportedFile(ValueError):
    pass


def extract_text(filename: str, data: bytes) -> str:
    """Plain text from an uploaded file. Raises UnsupportedFile on anything else."""
    name = filename.lower()
    ext = name[name.rfind("."):] if "." in name else ""
    if ext not in ALLOWED_EXTENSIONS:
        raise UnsupportedFile(f"Unsupported file type '{ext or filename}'. Use .txt, .md, .pdf or .html.")
    if ext == ".pdf":
        text = _pdf_text(data)
    else:
        try:
            text = data.decode("utf-8-sig")
        except UnicodeDecodeError:
            # Older Arabic files are often Windows-1256.
            text = data.decode("cp1256", errors="replace")
        if ext in (".html", ".htm"):
            text = _html_text(text)
    text = clean_extracted(text)
    if not text:
        raise UnsupportedFile("No text could be read from this file (a scanned PDF needs OCR first).")
    return text


def _pdf_text(data: bytes) -> str:
    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(data))
    pages = [(p.extract_text() or "") for p in reader.pages]
    return "\n\n".join(pages)


def _html_text(raw: str) -> str:
    raw = re.sub(r"(?is)<(script|style|noscript)\b.*?</\1>", " ", raw)
    raw = re.sub(r"(?i)<(br|/p|/div|/li|/h[1-6]|/tr)\b[^>]*>", "\n", raw)
    raw = re.sub(r"(?i)<h([1-6])\b[^>]*>", lambda m: "\n" + "#" * int(m.group(1)) + " ", raw)
    raw = re.sub(r"<[^>]+>", " ", raw)
    return html.unescape(raw)


def guess_title(text: str, filename: str) -> str:
    for line in text.splitlines():
        line = line.strip()
        if line:
            return line.lstrip("#").strip()[:200]
    return filename


@dataclass(frozen=True)
class Chunk:
    idx: int
    start: int
    end: int
    heading: str  # nearest heading above the chunk ("" if none)


HEADING_RE = re.compile(r"^(#{1,6})\s+(.*)$", re.MULTILINE)


def chunk_by_section(text: str, max_chars: int = 700, overlap_sentences: int = 1) -> list[Chunk]:
    """Sections first, then sentences.

    Each markdown section (or the whole text if there are none) is packed
    sentence by sentence into chunks of up to `max_chars`. Neighbouring chunks
    in the same section share `overlap_sentences`, so an answer that straddles
    a boundary is still whole in one chunk. Chunks never cross a heading,
    so "Warranty" text is never glued onto "Installation" text.
    """
    sections: list[tuple[str, int, int]] = []  # (heading, start, end)
    heads = list(HEADING_RE.finditer(text))
    if not heads or heads[0].start() > 0:
        end0 = heads[0].start() if heads else len(text)
        sections.append(("", 0, end0))
    for i, h in enumerate(heads):
        body_start = h.end()
        body_end = heads[i + 1].start() if i + 1 < len(heads) else len(text)
        sections.append((h.group(2).strip(), body_start, body_end))

    chunks: list[Chunk] = []
    for heading, s, e in sections:
        sents = split_sentences(text[s:e], base_offset=s)
        if not sents:
            continue
        i = 0
        while i < len(sents):
            j = i
            while j + 1 < len(sents) and sents[j + 1][1] - sents[i][0] <= max_chars:
                j += 1
            chunks.append(Chunk(len(chunks), sents[i][0], sents[j][1], heading))
            if j + 1 >= len(sents):
                break
            i = max(j + 1 - overlap_sentences, i + 1)
    return chunks


def chunk_fixed(text: str, size: int = 800) -> list[Chunk]:
    """Baseline chunker: fixed windows, no overlap, ignores headings and sentences."""
    return [Chunk(n, s, min(s + size, len(text)), "") for n, s in enumerate(range(0, len(text), size))]
