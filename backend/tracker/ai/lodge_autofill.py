"""Read a scanned signed package and suggest the lodge form's fields.

Local-first, and on a readable scan local-only. The text comes from PyMuPDF or
Tesseract (see document_extraction); the ministry is then a lookup against the
Ministry table, the signing date a pattern, the agenda section a keyword score
over the sections themselves. Nothing in here reaches an AI service.

That is deliberate twice over. A Secretary-signed package is the most sensitive
document SCDMS holds, and the ministry — the field worth filling most — is
masked to [ORG_1] on anything that does go out, so a model could not read it
back anyway. A table lookup cannot be defeated by masking.

Every value returned is a suggestion for the officer to check, never an answer:
the view stores nothing and creates nothing, and the form stays editable.

December 2026.
"""

from __future__ import annotations

import logging
import re
from datetime import date
from pathlib import Path

logger = logging.getLogger(__name__)

# How much of a long package to read. The fields we are after — letterhead,
# subject line, signature block — are at the front and the back of the
# submission itself, not buried in sixty pages of attachments.
MAX_CHARS = 20000

# Only the first pages are read. Every field the form wants is on the face of
# the submission — letterhead, subject line, the dates block — and OCR is by
# far the dearest part: the December 2026 scans ran 3-7 seconds for two pages,
# and one of them was 46 pages long. Over a stack of twenty packages that
# difference is the feature being usable or not.
AUTOFILL_PAGES = 2

_MONTHS = {
    "jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6,
    "jul": 7, "aug": 8, "sep": 9, "oct": 10, "nov": 11, "dec": 12,
}

# "14 December 2026", "14 Dec 2026"
_DATE_DMY = re.compile(
    r"\b(?P<d>\d{1,2})\s+(?P<m>[A-Za-z]{3,9})\.?,?\s+(?P<y>(?:19|20)\d{2})\b"
)
# "December 14, 2026"
_DATE_MDY = re.compile(
    r"\b(?P<m>[A-Za-z]{3,9})\.?\s+(?P<d>\d{1,2}),?\s+(?P<y>(?:19|20)\d{2})\b"
)
# "14/12/2026", "14-12-2026". Day first: Vanuatu government forms are DD/MM.
_DATE_NUM = re.compile(
    r"\b(?P<d>\d{1,2})[/-](?P<m>\d{1,2})[/-](?P<y>(?:19|20)\d{2})\b"
)
# "2026-12-14"
_DATE_ISO = re.compile(r"\b(?P<y>(?:19|20)\d{2})-(?P<m>\d{1,2})-(?P<d>\d{1,2})\b")

# Words that mark the signing date rather than any other date on the page.
_SIGNED_NEAR = re.compile(
    r"(?i)\b(?:signed|signature|dated|date\s+signed|date\s+of\s+signature|"
    r"secretary['’]?s?\s+signature|approved\s+on)\b"
)

# Real PSC board submission papers label the subject three ways, seen on the
# scans of December 2026: "Subject:", "SUBJECT:" and "Subject matter RE:".
# The optional "re" is what the third one needs.
_TITLE_LABEL = re.compile(
    r"(?im)^[ \t]*(?:subject(?:\s+matter)?|re|title|submission\s+title|matter)[ \t]*"
    r"(?:\bre\b[ \t]*)?[:\-][ \t]*(?P<v>[^\n]{6,200})"
)
# A subject that runs onto a second line ("… — Area Administrator / South
# Erromango — Mr Joe Nare Mete"). The continuation is taken only when the first
# line does not end in a full stop and the next line is not itself a label.
_NEXT_LABEL = re.compile(r"(?i)^[ \t]*[A-Za-z][A-Za-z \t]{2,30}[:.]")


def _parse_date(m: re.Match, numeric: bool) -> date | None:
    try:
        if numeric:
            month = int(m.group("m"))
        else:
            month = _MONTHS.get(m.group("m")[:3].lower(), 0)
        if not month:
            return None
        return date(int(m.group("y")), month, int(m.group("d")))
    except (ValueError, KeyError):
        return None


def find_dates(text: str) -> list[tuple[int, date]]:
    """Every date in the text, as (position, date)."""
    found: list[tuple[int, date]] = []
    for regex, numeric in (
        (_DATE_ISO, True), (_DATE_DMY, False), (_DATE_MDY, False), (_DATE_NUM, True),
    ):
        for m in regex.finditer(text):
            parsed = _parse_date(m, numeric)
            if parsed:
                found.append((m.start(), parsed))
    return found


def suggest_signed_on(text: str, *, today: date | None = None) -> date | None:
    """The date the Secretary signed, or None.

    A package is full of dates that are not it: the sitting that first
    considered the matter, when the ministry submitted, when the officer was
    appointed. Only a date sitting within 200 characters of a signing word is
    offered.

    There used to be a fallback here — the latest date that was not in the
    future — and the December 2026 scans showed how badly it misfires: on a
    report whose only front-page dates were a March sitting and a November
    submission, it confidently proposed the March sitting as the signing date.
    The signature itself is usually on the last page, which the two-page read
    never sees, so an empty box the officer fills is the honest answer.
    """
    today = today or date.today()
    dates = [(pos, d) for pos, d in find_dates(text[:MAX_CHARS]) if d <= today]
    if not dates:
        return None
    marks = [m.start() for m in _SIGNED_NEAR.finditer(text[:MAX_CHARS])]
    near = [d for pos, d in dates if any(abs(pos - mark) <= 200 for mark in marks)]
    return max(near) if near else None


def _normalise_org(value: str) -> str:
    """Fold the differences OCR and house style introduce.

    A scan gives "Ministry of Lands & Natural Resources" where the register
    holds "Ministry of Lands and Natural Resources", and Tesseract reads the
    capital I of MOIA as a lower-case l. Case, ampersands, punctuation and
    runs of whitespace all stop mattering here.
    """
    text = (value or "").lower()
    text = text.replace("&", " and ")
    text = re.sub(r"[^a-z0-9]+", " ", text)
    return f" {' '.join(text.split())} "


def suggest_ministry(text: str):
    """Match the package against the Ministry table. Returns a Ministry or None.

    Longest name first, so "Ministry of Health" does not win over "Ministry of
    Health and Medical Services" when both appear.
    """
    try:
        from ..models import Ministry

        ministries = list(Ministry.objects.all())
    except Exception:
        logger.exception("LODGE_AUTOFILL | could not load ministries")
        return None

    haystack = _normalise_org(text[:MAX_CHARS])
    best = None
    best_len = 0
    for ministry in ministries:
        name = _normalise_org(ministry.name).strip()
        if len(name) >= 6 and f" {name} " in haystack and len(name) > best_len:
            best, best_len = ministry, len(name)
    if best:
        return best

    # Fall back to the code, which letterheads print on their own ("MoIA").
    for ministry in ministries:
        code = _normalise_org(ministry.code).strip()
        if len(code) >= 3 and f" {code} " in haystack:
            return ministry
    return None


# Words too common across sections to tell them apart.
_SECTION_NOISE = {
    "and", "of", "the", "for", "or", "to", "in", "on", "matters", "other",
    "general", "commission", "psc", "public", "service", "items", "item",
}


def suggest_agenda_section(text: str) -> str | None:
    """Score each ordinary agenda section by its distinctive words.

    A section's label carries its number and often two alternatives
    ("5. Appointment / Acting Appointment"), so a section is scored by how many
    of its distinctive words appear, and is only suggested when it beats every
    other section outright. A tie is a coin toss, and the officer is better
    served by an empty box than by a wrong section.

    Special sections are meeting-only structure, so they are never suggested —
    including Matters Arising, which is a judgement about an earlier sitting
    that a scanner cannot make.
    """
    try:
        from ..models import AgendaSection

        sections = list(AgendaSection.objects.filter(is_special=False))
    except Exception:
        logger.exception("LODGE_AUTOFILL | could not load agenda sections")
        return None

    haystack = text[:MAX_CHARS].lower()
    scores: list[tuple[int, str]] = []
    for section in sections:
        words = {
            w for w in re.findall(r"[a-z]{4,}", (section.label or "").lower())
            if w not in _SECTION_NOISE
        }
        if not words:
            continue
        hits = sum(1 for w in words if re.search(rf"\b{re.escape(w)}", haystack))
        if hits:
            scores.append((hits, section.code))
    if not scores:
        return None
    scores.sort(reverse=True)
    if len(scores) > 1 and scores[0][0] == scores[1][0]:
        return None
    return scores[0][1]


def suggest_title(text: str) -> str:
    """The subject line if the package labels one, else nothing.

    Guessing a title from the first bold-looking line gives the letterhead or
    "PUBLIC SERVICE COMMISSION" far more often than the subject, and a wrong
    title is worse than an empty box the officer fills in.
    """
    head = text[:MAX_CHARS]
    m = _TITLE_LABEL.search(head)
    if not m:
        return ""
    title = m.group("v").strip()
    # Carry a wrapped subject onto one line.
    if not title.endswith("."):
        rest = head[m.end():].lstrip("\r\n")
        nxt = rest.split("\n", 1)[0].strip() if rest else ""
        if nxt and len(nxt) <= 120 and not _NEXT_LABEL.match(nxt):
            title = f"{title} {nxt}"
    title = re.sub(r"\s+", " ", title).strip(" .-\u2013\u2014:")
    return title[:200]


def read_package(*, file_path, original_name: str, today: date | None = None) -> tuple[dict, str | None]:
    """Extract text locally and suggest the lodge form's fields.

    Returns (suggestions, error). Suggestions carry only what was actually
    found; a field the scan does not support is simply absent, so the form
    leaves it for the officer rather than filling it with a guess.
    """
    from .document_extraction import local_ocr_text, pdf_text_with_ocr

    path = Path(file_path)
    if not path.is_file():
        return {}, "File not found on disk."

    try:
        if (original_name or "").lower().endswith(".pdf"):
            text = pdf_text_with_ocr(
                path, max_pages=AUTOFILL_PAGES, max_ocr_pages=AUTOFILL_PAGES,
            )
        else:
            text = local_ocr_text(path, original_name)
    except Exception:
        logger.exception("LODGE_AUTOFILL | extraction failed for %s", original_name)
        return {}, "Could not read the scan."

    if not (text or "").strip():
        return {}, (
            "No text could be read from this scan. Fill the fields in by hand — "
            "a photographed or low-resolution page often cannot be read."
        )

    out: dict = {"characters_read": len(text)}
    ministry = suggest_ministry(text)
    if ministry:
        out["ministry"] = ministry.pk
        out["ministry_name"] = ministry.name
    section = suggest_agenda_section(text)
    if section:
        out["agenda_category"] = section
    signed_on = suggest_signed_on(text, today=today)
    if signed_on:
        out["paper_signed_on"] = signed_on.isoformat()
    title = suggest_title(text)
    if title:
        out["title"] = title
    return out, None
