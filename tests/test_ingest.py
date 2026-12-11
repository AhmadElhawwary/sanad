import pytest

from sanad.ingest import UnsupportedFile, chunk_by_section, chunk_fixed, extract_text, guess_title

DOC = """# Title

Intro sentence one. Intro sentence two.

## Warranty

The warranty lasts 24 months. It does not cover water damage. Keep your receipt.

## Installation

Installation takes one day.
"""


def test_section_chunks_point_at_the_original_text():
    for c in chunk_by_section(DOC):
        piece = DOC[c.start:c.end]
        assert piece == piece.strip() and piece
        assert "#" not in piece  # heading lines are metadata, not chunk text


def test_chunks_never_cross_headings():
    chunks = chunk_by_section(DOC)
    by_heading = {c.heading: DOC[c.start:c.end] for c in chunks}
    assert "Installation" not in by_heading["Warranty"]
    assert by_heading["Installation"] == "Installation takes one day."


def test_long_sections_are_split_with_one_sentence_overlap():
    text = "## H\n" + " ".join(f"Sentence number {i} is here." for i in range(40))
    chunks = chunk_by_section(text, max_chars=200)
    assert len(chunks) > 3
    assert all(c.end - c.start <= 200 for c in chunks)
    for a, b in zip(chunks, chunks[1:]):
        assert b.start < a.end  # overlap
    assert chunks[-1].end == len(text)


def test_fixed_chunker_covers_everything():
    chunks = chunk_fixed("x" * 2000, size=800)
    assert [(c.start, c.end) for c in chunks] == [(0, 800), (800, 1600), (1600, 2000)]


def test_html_is_reduced_to_text_with_headings():
    text = extract_text("page.html", b"<html><script>x()</script><h2>Fees</h2><p>250 EGP&nbsp;each</p></html>")
    assert "## Fees" in text and "250 EGP" in text and "x()" not in text


def test_windows_1256_arabic_files_are_read():
    assert extract_text("old.txt", "مكتبة الواحة".encode("cp1256")) == "مكتبة الواحة"


def test_unsupported_and_empty_files_are_refused():
    with pytest.raises(UnsupportedFile):
        extract_text("photo.jpg", b"\xff\xd8")
    with pytest.raises(UnsupportedFile):
        extract_text("empty.txt", b"   ")


def _tiny_pdf(text: str) -> bytes:
    """A one-page PDF with `text` in Helvetica, written by hand (no extra library)."""
    stream = f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET".encode()
    objs = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>",
        b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out, offsets = b"%PDF-1.4\n", []
    for i, o in enumerate(objs, 1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % i + o + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1)
    out += b"".join(b"%010d 00000 n \n" % off for off in offsets)
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, xref)
    return out


def test_pdf_text_is_extracted():
    assert "Battery warranty is ten years" in extract_text("faq.pdf", _tiny_pdf("Battery warranty is ten years"))


def test_title_comes_from_the_first_line():
    assert guess_title("# Fees\n\ntext", "a.md") == "Fees"
