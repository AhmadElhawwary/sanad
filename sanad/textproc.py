"""Text processing for Arabic and English.

Two rules guide this module:

1. The original text is never changed. Everything we index is derived from it,
   and every citation points back into the original with character offsets.
2. Normalization happens at *search* time on both sides (documents and
   questions), so "اولي", "أولى" and "الأُولَى" all meet in the same place.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

# --- character classes -------------------------------------------------------

ARABIC_RANGE = re.compile(r"[؀-ۿݐ-ݿࢠ-ࣿ]")
# Harakat (fatha, damma, kasra, tanween, shadda, sukun), superscript alef, Quranic marks.
DIACRITICS = re.compile(r"[ؐ-ًؚ-ٰٟۖ-ۭ]")
TATWEEL = "ـ"

# Arabic-Indic (٠-٩) and Eastern Arabic-Indic (۰-۹) digits -> ASCII.
DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")

# Letter folding applied to the *index*, never shown to the user.
LETTER_FOLD = str.maketrans(
    {
        "أ": "ا", "إ": "ا", "آ": "ا", "ٱ": "ا",  # alef with hamza / madda / wasla
        "ى": "ي",  # alef maqsura is often typed as ya (and the other way round)
        "ة": "ه",  # ta marbuta is often typed as ha
        "ؤ": "و", "ئ": "ي",  # hamza carriers
        "ک": "ك", "ی": "ي",  # Persian keyboard forms that appear in Arabic text
    }
)

# Words, numbers (with decimal points, e.g. 3.5 or 192.168.8.1) and codes that mix
# letters and digits ("X2", "802.11ax") are each one token.
TOKEN_RE = re.compile(r"[^\W_]+(?:[.,][0-9]+)*", re.UNICODE)

# Function words: excluded from "did the passage cover the question?" checks.
# They are still indexed, because BM25's IDF already gives them little weight.
STOPWORDS_AR = {
    "ما", "ماذا", "كم", "متي", "هل", "كيف", "اين", "لماذا", "من", "في", "علي", "عن",
    "الي", "او", "ثم", "مع", "هو", "هي", "هم", "ذلك", "هذا", "هذه", "التي", "الذي",
    "الذين", "ان", "انه", "كان", "كانت", "لا", "لم", "لن", "قد", "كل", "بعد", "قبل",
    "عند", "اذا", "اي", "بين", "حتي", "منذ", "يكون", "تكون", "ايضا", "وما", "فما",
    "لدي", "عليه", "فيه", "منه", "به", "له", "لها", "بها", "منها", "فيها", "عليها",
    "يجب", "يمكن", "يجوز", "هناك", "يحق", "اذكر",
}
STOPWORDS_EN = {
    "a", "an", "the", "is", "are", "was", "were", "be", "been", "do", "does", "did",
    "what", "which", "who", "whom", "when", "where", "why", "how", "many", "much",
    "of", "in", "on", "at", "to", "for", "from", "by", "with", "about", "and", "or",
    "if", "it", "its", "i", "my", "me", "we", "our", "you", "your", "can", "could",
    "should", "would", "will", "there", "this", "that", "these", "those", "as", "into",
    "than", "then", "so", "not", "no", "have", "has", "had", "long", "get", "any",
    "need", "after", "before", "per", "up", "out", "tell",
}
STOPWORDS = STOPWORDS_AR | STOPWORDS_EN

# Light stemming: strip common clitics/prefixes and a few suffixes.
# Ordered longest first. Only applied when enough of the word remains.
AR_PREFIXES = ("وبال", "وكال", "فبال", "وال", "فال", "بال", "كال", "لل", "ال", "و", "ف", "ب", "ل")
AR_SUFFIXES = ("هما", "كما", "ات", "ون", "ين", "ان", "ها", "هم", "كم", "نا", "يه", "ه", "ي")


def is_arabic(text: str) -> bool:
    return bool(ARABIC_RANGE.search(text))


def detect_language(text: str) -> str:
    """'ar' when most letters are Arabic, else 'en'."""
    letters = [c for c in text if c.isalpha()]
    if not letters:
        return "en"
    ar = sum(1 for c in letters if ARABIC_RANGE.match(c))
    return "ar" if ar / len(letters) >= 0.4 else "en"


def clean_extracted(text: str) -> str:
    """Repair text that comes out of PDFs and HTML before it is stored.

    NFKC maps Arabic *presentation forms* (U+FB50-U+FEFF, which many PDFs
    contain instead of normal letters) back to ordinary letters. Without it,
    a PDF's "ﺍﻟﻤﻜﺘﺒﺔ" would never match a typed "المكتبة".
    """
    text = unicodedata.normalize("NFKC", text)
    text = text.replace("‏", "").replace("‎", "").replace("﻿", "")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def normalize(text: str) -> str:
    """Search-time normalization (both languages). Never shown to users."""
    text = unicodedata.normalize("NFKC", text)
    text = DIACRITICS.sub("", text).replace(TATWEEL, "")
    text = text.translate(DIGITS).translate(LETTER_FOLD)
    return text.lower()


def light_stem(token: str) -> str:
    """A deliberately small Arabic light stemmer.

    Full morphological analysis (roots) over-merges words for retrieval:
    كتب, مكتبة and كاتب share a root but mean different things. Stripping
    only the article and attached pronouns keeps meaning while joining
    "المكتبة", "بالمكتبة" and "مكتبة". English tokens get a plural strip.
    """
    if any(ch.isdigit() for ch in token):
        return token
    if ARABIC_RANGE.search(token):
        for p in AR_PREFIXES:
            if token.startswith(p) and len(token) - len(p) >= 3:
                token = token[len(p):]
                break
        for s in AR_SUFFIXES:
            if token.endswith(s) and len(token) - len(s) >= 3:
                token = token[: -len(s)]
                break
        return token
    if len(token) > 4 and token.endswith("ies"):
        return token[:-3] + "y"
    if len(token) > 3 and token.endswith("s") and not token.endswith("ss"):
        return token[:-1]
    return token


@dataclass(frozen=True)
class Analyzer:
    """Turns text into index terms. The flags exist so the evaluation can
    measure what each step is worth (see eval/run_eval.py)."""

    normalize: bool = True
    stem: bool = True

    def terms(self, text: str) -> list[str]:
        if self.normalize:
            text = normalize(text)
        else:
            text = text.lower()
        tokens = TOKEN_RE.findall(text)
        if self.stem:
            tokens = [light_stem(t) for t in tokens]
        return tokens

    def content_terms(self, text: str) -> list[str]:
        """Terms that carry meaning (stopwords removed, checked before stemming)."""
        base = normalize(text) if self.normalize else text.lower()
        out = []
        for tok in TOKEN_RE.findall(base):
            if normalize(tok) in STOPWORDS:
                continue
            out.append(light_stem(tok) if self.stem else tok)
        return out


def char_ngrams(text: str, n_min: int = 3, n_max: int = 5) -> list[str]:
    """Character n-grams inside each normalized word, with word boundaries.

    These match across Arabic morphology that the light stemmer misses
    (broken plurals aside), e.g. "التكاثف" and "تكاثف" share most n-grams.
    """
    grams: list[str] = []
    for word in TOKEN_RE.findall(normalize(text)):
        w = f"#{word}#"
        for n in range(n_min, n_max + 1):
            if len(w) < n:
                continue
            grams.extend(w[i : i + n] for i in range(len(w) - n + 1))
    return grams


# --- sentences ----------------------------------------------------------------

SENT_END = re.compile(r"(?<=[.!?؟。])\s+|\n+")


def split_sentences(text: str, base_offset: int = 0) -> list[tuple[int, int]]:
    """Return (start, end) spans of sentences in `text`, offset by `base_offset`.

    Handles the Arabic question mark (؟) and treats line breaks as boundaries,
    since documents use headings and list items without full stops.
    """
    spans = []
    pos = 0
    for m in SENT_END.finditer(text):
        end = m.start()
        if text[pos:end].strip():
            s, e = _strip_span(text, pos, end)
            spans.append((base_offset + s, base_offset + e))
        pos = m.end()
    if text[pos:].strip():
        s, e = _strip_span(text, pos, len(text))
        spans.append((base_offset + s, base_offset + e))
    return spans


def _strip_span(text: str, s: int, e: int) -> tuple[int, int]:
    while s < e and text[s].isspace():
        s += 1
    while e > s and text[e - 1].isspace():
        e -= 1
    return s, e
