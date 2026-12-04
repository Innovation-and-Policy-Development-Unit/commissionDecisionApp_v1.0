"""
Outbound-data controls for AI calls.

Everything the AI features send to the external model provider passes through
``claude_client``; this module is what that client consults first. It exists
because DCDT raised the concern that case data leaves the country for the
model provider. It provides:

* a master switch and per-feature switches (admin-editable, no redeploy);
* an egress block for sensitive cases — compliance / discipline, Health
  Commission and medical claims — any outgoing text that mentions one of
  their reference numbers is refused;
* a switch for sending document images/PDFs (off by default);
* pseudonymisation: people's names, emails, phone numbers and ID numbers are
  swapped for tokens like ``[PERSON_1]`` before sending, and swapped back in
  the reply, so the provider never sees them.

Settings live in ``SystemSetting`` (Administration → System config), with the
Django settings / environment as the fallback default.

Limits worth knowing: masking recognises names that exist in SCDMS records
(user accounts, Form 3-7 people) plus emails, phone numbers and ID-number
patterns. A name typed only inside free text for someone with no record, or a
description that identifies a person without naming them, is not caught.
"""

from __future__ import annotations

import json
import logging
import re
import time
from typing import Iterable

logger = logging.getLogger("scdms.app")

# SystemSetting keys (also used by the admin UI).
KEY_ENABLED = "AI_ENABLED"
KEY_MASK = "AI_MASK_PERSONAL_DATA"
KEY_IMAGES = "AI_SEND_DOCUMENT_IMAGES"
KEY_BLOCK_SENSITIVE = "AI_BLOCK_SENSITIVE_CASES"
KEY_DISABLED_FEATURES = "AI_DISABLED_FEATURES"

SENSITIVE_UNITS = ("compliance",)
# Agenda sections whose papers never go to external AI: 3. Discipline /
# Compliance, 4. Health Commission and 12. Medical Claim. A paper counts as in
# one of these if its lodge-time category says so, if it has none and its form
# type's category says so, or if it has been placed in one on an agenda.
SENSITIVE_AGENDA_CATEGORIES = ("discipline_compliance", "health_commission", "medical_claim")

SENSITIVE_MESSAGE = (
    "Not sent to the AI service: this is a compliance / discipline, health or "
    "medical case, which is kept out of external AI processing."
)
IMAGES_MESSAGE = (
    "Document images are not sent to the external AI service "
    "(the 'Send document images' privacy setting is off)."
)
DISABLED_MESSAGE = "AI features are switched off by an administrator."


class EgressBlocked(Exception):
    """Raised when outgoing text must not leave the system."""


# ── settings ────────────────────────────────────────────────────────────────

def _setting(key: str, default: str | None = None) -> str | None:
    try:
        from ..models import SystemSetting

        val = SystemSetting.get_val(key)
        if val is not None and str(val).strip() != "":
            return str(val).strip()
    except Exception:
        pass
    try:
        from django.conf import settings

        env = getattr(settings, key, None)
        if env is not None and str(env).strip() != "":
            return str(env).strip()
    except Exception:
        pass
    return default


def _flag(key: str, default: bool) -> bool:
    raw = _setting(key)
    if raw is None:
        return default
    return raw.lower() in ("1", "true", "yes", "on")


def ai_master_enabled() -> bool:
    return _flag(KEY_ENABLED, True)


def mask_enabled() -> bool:
    return _flag(KEY_MASK, True)


def images_allowed() -> bool:
    return _flag(KEY_IMAGES, False)


def block_sensitive_enabled() -> bool:
    return _flag(KEY_BLOCK_SENSITIVE, True)


def disabled_features() -> set[str]:
    raw = _setting(KEY_DISABLED_FEATURES, "") or ""
    return {s.strip() for s in raw.split(",") if s.strip()}


def feature_enabled(slug: str) -> bool:
    return slug not in disabled_features()


# ── sensitive cases ─────────────────────────────────────────────────────────

def sensitive_reason(submission) -> str | None:
    """Why this submission must stay out of external AI, or None."""
    if not block_sensitive_enabled() or submission is None:
        return None
    if (getattr(submission, "routed_unit", "") or "") in SENSITIVE_UNITS:
        return SENSITIVE_MESSAGE
    if _submission_categories(submission) & set(SENSITIVE_AGENDA_CATEGORIES):
        return SENSITIVE_MESSAGE
    return None


def _submission_categories(submission) -> set[str]:
    """Every agenda section this submission belongs to, on any of the three readings."""
    cats: set[str] = set()
    own = (getattr(submission, "agenda_category", "") or "").strip().lower()
    if own:
        cats.add(own)
    try:
        from ..models import AgendaItem, PSCFormType

        code = (getattr(submission, "form_type_code", "") or "").strip()
        if not own and code:
            ft = PSCFormType.objects.filter(code__iexact=code).values_list("agenda_category", flat=True).first()
            if ft:
                cats.add(ft.strip().lower())
        if getattr(submission, "pk", None):
            cats.update(
                (c or "").strip().lower()
                for c in AgendaItem.objects.filter(submission_id=submission.pk).values_list("category", flat=True)
            )
    except Exception:
        logger.exception("AI_PRIVACY | could not resolve agenda categories")
    return cats


def _sensitive_submission_q():
    """Queryset filter matching every sensitive submission (same rules as sensitive_reason)."""
    from django.db.models import Q

    from ..models import PSCFormType

    q = (
        Q(routed_unit__in=SENSITIVE_UNITS)
        | Q(agenda_category__in=SENSITIVE_AGENDA_CATEGORIES)
        | Q(agenda_placements__category__in=SENSITIVE_AGENDA_CATEGORIES)
    )
    codes = PSCFormType.objects.filter(
        agenda_category__in=SENSITIVE_AGENDA_CATEGORIES
    ).values_list("code", flat=True)
    by_form = Q()
    for code in codes:
        if code:
            by_form |= Q(form_type_code__iexact=code)
    if by_form:
        q |= Q(agenda_category="") & by_form
    return q


def gate(slug: str, submission=None) -> str | None:
    """Reason an AI feature must not run for this submission, or None to proceed."""
    if not ai_master_enabled():
        return DISABLED_MESSAGE
    if not feature_enabled(slug):
        return f"The AI feature '{slug}' is switched off by an administrator."
    return sensitive_reason(submission)


_REF_CACHE: dict = {"at": 0.0, "regex": None}
_REF_TTL = 60.0


def _restricted_reference_regex():
    now = time.monotonic()
    if now - _REF_CACHE["at"] < _REF_TTL:
        return _REF_CACHE["regex"]
    regex = None
    try:
        from ..models import Submission

        refs = list(
            Submission.objects.filter(_sensitive_submission_q())
            .values_list("reference_number", flat=True)
            .distinct()
        )
        if refs:
            regex = re.compile("|".join(re.escape(r) for r in sorted(refs, key=len, reverse=True)))
    except Exception:
        logger.exception("AI_PRIVACY | could not load restricted references")
        # Fail closed is impossible here without blocking everything; the
        # task-level gates still apply. Keep the previous value on error.
        regex = _REF_CACHE["regex"]
    _REF_CACHE.update(at=now, regex=regex)
    return regex


def check_egress(texts: Iterable[str]) -> None:
    """Raise EgressBlocked if any outgoing text mentions a sensitive case."""
    if not block_sensitive_enabled():
        return
    regex = _restricted_reference_regex()
    if regex is None:
        return
    for text in texts:
        if text and regex.search(text):
            raise EgressBlocked(SENSITIVE_MESSAGE)


# ── masking ─────────────────────────────────────────────────────────────────

_EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
# Phones: +678 / 678 prefixed, "xxx xxxx" / "xxx-xxxx", or digits after a label.
# Bare 7-digit numbers are left alone — they are usually amounts or post numbers.
_PHONE_RE = re.compile(
    r"(?<![\w.-])(?:\+?678[ -]?\d{2,3}[ -]?\d{4}|\d{3}[ -]\d{4})(?![\w-])"
    r"|(?i:(?<=tel)|(?<=phone)|(?<=mobile)|(?<=contact)|(?<=ph))[:.\s#]*\d[\d ]{4,10}\d(?![\w-])"
)
_ID_RE = re.compile(
    r"(?i:passport|national\s*id|nid|id\s*no\.?)\s*(?:no\.?|number|#|:)?\s*[A-Z0-9][A-Z0-9-]{4,}"
)
_TOKEN_RE = re.compile(r"\[(PERSON|EMAIL|PHONE|ID)_(\d+)\]")

# Words that look like names/usernames but must never be masked.
_STOPWORDS = {
    "admin", "system", "secretary", "chairman", "chairperson", "commission",
    "commissioner", "commissioners", "principal", "manager", "director",
    "general", "public", "service", "vanuatu", "ministry", "department",
    "officer", "senior", "acting", "female", "male", "other",
}

_NAMES_CACHE: dict = {"at": 0.0, "regex": None}
_NAMES_TTL = 300.0


def _known_name_strings() -> set[str]:
    names: set[str] = set()
    try:
        from django.contrib.auth import get_user_model

        for first, last, username in get_user_model().objects.values_list(
            "first_name", "last_name", "username"
        ):
            full = f"{first} {last}".strip()
            if full:
                names.add(full)
            for part in (first, last):
                if part and len(part) >= 5:
                    names.add(part)
            if username and len(username) >= 5:
                names.add(username)
    except Exception:
        logger.exception("AI_PRIVACY | could not load user names")
    try:
        from ..models import PSCForm37Data

        for row in PSCForm37Data.objects.values_list(
            "proposed_employee_name", "director_name", "dg_name", "secretary_name"
        ):
            for value in row:
                value = (value or "").strip()
                if not value:
                    continue
                names.add(value)
                for part in re.split(r"\s+", value):
                    part = part.strip(".,;:()")
                    if len(part) >= 5:
                        names.add(part)
    except Exception:
        logger.exception("AI_PRIVACY | could not load Form 3-7 names")
    return {n for n in names if n.lower() not in _STOPWORDS and len(n) >= 3}


def _names_regex():
    now = time.monotonic()
    if now - _NAMES_CACHE["at"] < _NAMES_TTL:
        return _NAMES_CACHE["regex"]
    names = _known_name_strings()
    regex = None
    if names:
        alt = "|".join(re.escape(n) for n in sorted(names, key=len, reverse=True))
        regex = re.compile(rf"(?<![\w])(?:{alt})(?![\w])", re.IGNORECASE)
    _NAMES_CACHE.update(at=now, regex=regex)
    return regex


def clear_caches() -> None:
    _REF_CACHE.update(at=0.0, regex=None)
    _NAMES_CACHE.update(at=0.0, regex=None)


class Masker:
    """Swap personal data for tokens on the way out, and back on the way in.

    One instance per outgoing call, so tokens are stable within the call
    (the same person is always the same token) and never leak between calls.
    """

    def __init__(self, enabled: bool | None = None):
        self.enabled = mask_enabled() if enabled is None else enabled
        self._by_value: dict[tuple[str, str], str] = {}
        self._by_token: dict[str, str] = {}
        self._counts: dict[str, int] = {}

    def _token(self, kind: str, original: str) -> str:
        key = (kind, original.lower())
        token = self._by_value.get(key)
        if token is None:
            self._counts[kind] = self._counts.get(kind, 0) + 1
            token = f"[{kind}_{self._counts[kind]}]"
            self._by_value[key] = token
            self._by_token[token] = original
        return token

    def mask(self, text: str | None) -> str:
        if not text or not self.enabled:
            return text or ""
        out = _EMAIL_RE.sub(lambda m: self._token("EMAIL", m.group(0)), text)
        out = _ID_RE.sub(lambda m: self._token("ID", m.group(0)), out)
        out = _PHONE_RE.sub(lambda m: self._token("PHONE", m.group(0)), out)
        names = _names_regex()
        if names is not None:
            out = names.sub(lambda m: self._token("PERSON", m.group(0)), out)
        return out

    def unmask(self, text: str | None, *, json_safe: bool = False) -> str:
        """Restore originals. ``json_safe`` escapes them for use inside a JSON string."""
        if not text or not self._by_token:
            return text or ""

        def repl(m: re.Match) -> str:
            original = self._by_token.get(m.group(0))
            if original is None:
                return m.group(0)
            return json.dumps(original)[1:-1] if json_safe else original

        return _TOKEN_RE.sub(repl, text)

    @property
    def masked_count(self) -> int:
        return len(self._by_token)
