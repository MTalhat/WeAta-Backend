"""Read course files page by page and decide which ones may be used. No database, no LLM.

Files are never written to disk. Only the text of accepted files goes on to storage.
"""
from __future__ import annotations

import hashlib
import io
from collections import Counter
import re
import unicodedata
import zipfile
from dataclasses import dataclass
from typing import Any, Iterator

from pptx import Presentation
from pypdf import PdfReader

MAX_BYTES = 40 * 1024 * 1024
MAX_UNPACKED = 400 * 1024 * 1024
MAX_PAGES = 500
MAX_WEEK = 20
MIN_QUOTE = 15  # characters without spaces


class Refused(ValueError):
    """The file cannot be used. The message is shown to the student."""


@dataclass(frozen=True)
class Unit:
    page: int
    text: str


def _fold(text: str) -> str:
    """Lower case without accents, so Turkish names match in any spelling."""
    plain = "".join(c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c))
    return plain.casefold().replace("ı", "i").replace("\u0307", "")


# LaTeX slides store some Turkish letters as an accent followed by the plain letter.
_SPLIT_LETTERS = {"\u02d8g": "ğ", "\u02d8G": "Ğ", "\u00b8s": "ş", "\u00b8S": "Ş", "\u00b8c": "ç", "\u00b8C": "Ç",
                  "\u02d9I": "İ", "\u00a8o": "ö", "\u00a8O": "Ö", "\u00a8u": "ü", "\u00a8U": "Ü"}


def _tidy(text: str) -> str:
    text = re.sub("|".join(_SPLIT_LETTERS), lambda m: _SPLIT_LETTERS[m[0]], text)
    text = unicodedata.normalize("NFKC", text).replace("\x0b", "\n").replace("\r", "\n")
    text = "".join(c for c in text if c in "\n\t" or unicodedata.category(c) not in ("Cc", "Cf", "Cs"))
    lines = (re.sub(r"[ \t]+", " ", line).strip() for line in text.split("\n"))
    return "\n".join(line for line in lines if line)


def clean(text: str) -> str:
    """Drop contact details and 11-digit national ids before anything is stored."""
    text = re.sub(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+", "[removed]", _tidy(text))
    return re.sub(r"(?<!\d)\d{11}(?!\d)", "[removed]", text)


# --- Reading -------------------------------------------------------------------------

def _shape_text(shapes: Any) -> Iterator[str]:
    for shape in shapes:
        if hasattr(shape, "shapes"):
            yield from _shape_text(shape.shapes)
        elif getattr(shape, "has_table", False) and shape.has_table:
            for row in shape.table.rows:
                yield " | ".join(" ".join(cell.text.split()) for cell in row.cells)
        elif shape.has_text_frame:
            yield shape.text_frame.text


def _read_pptx(data: bytes) -> list[str]:
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        if sum(item.file_size for item in archive.infolist()) > MAX_UNPACKED:
            raise Refused("The presentation is too large when unpacked.")
    return ["\n".join(_shape_text(slide.shapes)) for slide in Presentation(io.BytesIO(data)).slides]


def _read_pdf(data: bytes) -> list[str]:
    reader = PdfReader(io.BytesIO(data))
    if len(reader.pages) > MAX_PAGES:
        raise Refused(f"The file has more than {MAX_PAGES} pages.")
    return [page.extract_text() or "" for page in reader.pages]


def read_units(name: str, data: bytes) -> list[Unit]:
    suffix = name.rsplit(".", 1)[-1].lower() if "." in name else ""
    if suffix == "ppt":
        raise Refused("This is the old PowerPoint format. Save it as .pptx or PDF and add it again.")
    readers = {"pptx": _read_pptx, "pdf": _read_pdf}
    if suffix not in readers:
        raise Refused("Only .pptx and .pdf files can be read.")
    try:
        pages = readers[suffix](data)
    except Refused:
        raise
    except Exception as err:  # the parsers raise many types for damaged or locked files
        raise Refused("The file is damaged or locked, so it could not be read.") from err
    if len(pages) > MAX_PAGES:
        raise Refused(f"The file has more than {MAX_PAGES} pages.")
    return [Unit(i, _tidy(text)) for i, text in enumerate(pages, 1)]


# --- Screening -----------------------------------------------------------------------

def name_problem(name: str) -> str:
    """Why a file should be skipped because of its name, or an empty string."""
    text = _fold(name.rsplit(".", 1)[0]).replace("_", " ")
    if re.search(r"(?<![a-z])(eski|old|outdated)(?![a-z])", text):
        return "The name says it is an old version."
    exam = re.search(r"quiz|vize|final|sinav|butunleme|midterm|exam|odev", text)
    marks = re.search(r"notlari|not listesi|sonuc|(?<![a-z])(?:results?|grades?|scores?)(?![a-z])|puan", text)
    if exam and marks and not re.search(r"ders ?not|lecture", text):
        return "It looks like a grade list, which may contain other students' results."
    return ""


def has_student_list(units: list[Unit]) -> bool:
    """Three or more ids on one page, each next to a name or a mark.

    Array drawings also give long digit strings, but those stand alone or beside each other.
    """
    word, mark = r"[^\W\d_]{2,}", r"(?<!\d)\d{1,3}(?!\d)"
    for unit in units:
        lines = re.sub(r"https?://\S+", " ", unit.text).split("\n")
        ids = set()
        for i, line in enumerate(lines):
            found = re.search(r"(?<![\w.])\d{9,11}(?![\w.])", line)
            if not found or found[0].endswith("00000"):
                continue
            rest = line.replace(found[0], " ", 1)
            after = lines[i + 1] if i + 1 < len(lines) and not rest.strip() else ""
            if re.search(word, rest) or re.search(mark, rest) or re.fullmatch(rf"{word}(?:[ .]+{word}){{1,3}}", after):
                ids.add(found[0])
        if len(ids) >= 3:
            return True
    return False


def drop_repeated(units: list[Unit]) -> list[Unit]:
    """Remove footers such as the lecturer's name, which would hide that a page is nearly empty."""
    if len(units) < 5:
        return units

    def key(line: str) -> str:
        return re.sub(r"\d+", "#", line)

    seen = Counter(k for u in units for k in {key(line) for line in u.text.split("\n")})
    # Lines without letters are array values or code brackets, never a footer worth removing.
    repeated = {k for k, n in seen.items() if n > len(units) * 0.6 and re.search(r"[^\W\d_]{2,}", k)}
    return [Unit(u.page, "\n".join(line for line in u.text.split("\n") if key(line) not in repeated)) for u in units]


def guess_week(name: str) -> int:
    """Week number from names such as 'Hafta-3 ...', 'Sunu 6' or '10-sorting'. 0 means unknown."""
    text = _fold(name.rsplit(".", 1)[0]).replace("_", " ")
    found = (re.search(r"(?:hafta|week|sunu|ders|lecture|lec)[\s\-:.]*(\d{1,2})(?!\d)", text)
             or re.match(r"\s*(\d{1,2})(?![0-9a-z])", text))
    week = int(found[1]) if found else 0
    return week if 1 <= week <= MAX_WEEK else 0


def fingerprint(units: list[Unit]) -> str:
    return hashlib.sha256("\f".join(u.text for u in units).encode()).hexdigest()


# --- Checking a quote ----------------------------------------------------------------

def _squeeze(text: str) -> str:
    """PDF line breaks and spacing differ from the slide, so compare without spaces."""
    text = unicodedata.normalize("NFKC", text).casefold().replace("\u0307", "")
    text = re.sub(r"[\u2010-\u2015\u2212]", "-", text)
    text = re.sub(r"[\u201c\u201d\u201e\u00ab\u00bb]", '"', re.sub(r"[\u2018\u2019]", "'", text))
    return re.sub(r"[\s\u00ad\u2022\u25cf\u25aa]+", "", text)


def quote_on_page(quote: str, page_text: str) -> bool:
    wanted = _squeeze(quote)
    return len(wanted) >= MIN_QUOTE and wanted in _squeeze(page_text)
