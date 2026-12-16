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

_TITLE_LABEL = re.compile(
    r"(?im)^\s*(?:subject|re|title|submission\s+title|matter)\s*[:\-]\s*(?P<v>[^\n]{6,200})\s*$"
)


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
    """The date the Secretary signed.

    A package carries many dates — the ministry's own letter, the officer's
    appointment, the meeting it is bound for. The one we want sits beside a
    signature, so a date within 200 characters of a signing word wins. With no
    such date, the latest date that is not in the future is the next best
    guess: a signature is the last thing to go on a package.
    """
    today = today or date.today()
    dates = [(pos, d) for pos, d in find_dates(text[:MAX_CHARS]) if d <= today]
    if not dates:
        return None
    marks = [m.start() for m in _SIGNED_NEAR.finditer(text[:MAX_CHARS])]
    near = [d for pos, d in dates if any(abs(pos - mark) <= 200 for mark in marks)]
    if near:
        return max(near)
    return max(d for _, d in dates)


def suggest_ministry(text: str):
    """Match the package against the Ministry table. Returns a Ministry or None.

    Longest name first, so "Ministry of Health" does not win over "Ministry of
    Health and Medical Services" when both exist.
    """
    try:
        from ..models import Ministry

        ministries = list(Ministry.objects.all())
    except Exception:
        logger.exception("LODGE_AUTOFILL | could not load ministries")
        return None

    haystack = text[:MAX_CHARS].lower()
    best = None
    best_len = 0
    for ministry in ministries:
        name = (ministry.name or "").strip()
        if len(name) >= 6 and name.lower() in haystack and len(name) > best_len:
            best, best_len = ministry, len(name)
    if best:
        return best

    # Fall back to the code, which letterheads use on their own ("MoIA").
    for ministry in ministries:
        code = (ministry.code or "").strip()
        if len(code) >= 3 and re.search(rf"(?<![\w]){re.escape(code)}(?![\w])", text[:MAX_CHARS], re.I):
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
    "REPUBLIC OF VANUATU" far more often than the subject, and a wrong title is
    worse than an empty box the officer fills in.
    """
    head = text[:MAX_CHARS]
    m = _TITLE_LABEL.search(head)
    if not m:
        return ""
    title = re.sub(r"\s+", " ", m.group("v")).strip(" .-–—:")
    return title[:200]


def read_package(*, file_path, original_name: str, today: date | None = None) -> tuple[dict, str | None]:
    """Extract text locally and suggest the lodge form's fields.

    Returns (suggestions, error). Suggestions carry only what was actually
    found; a field the scan does not support is simply absent, so the form
    leaves it for the officer rather than filling it with a guess.
    """
    from .document_extraction import local_ocr_text

    path = Path(file_path)
    if not path.is_file():
        return {}, "File not found on disk."

    try:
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
