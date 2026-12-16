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
* pseudonymisation: people's names, emails, phone numbers, ID, VNPF, bank
  account and employee numbers, dates of birth and addresses are swapped for
  tokens like ``[PERSON_1]`` before sending, and swapped back in the reply, so
  the provider never sees them;
* a leftover check: if what is about to be sent still contains what look like
  names SCDMS could not hide, the call is refused instead of sent.

Settings live in ``SystemSetting`` (Administration → System config), with the
Django settings / environment as the fallback default.

Names are found four ways, all plain rules on the server: names SCDMS holds
(accounts, form fields, an admin list), names given away by context (titles,
labels, initials), labelled identifiers, and a final check for leftover runs
of capitalised words that are not ordinary words. Limits worth knowing: a lone
unknown first or last name with no title or label, or a description that
identifies a person without naming them, is still not caught.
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
KEY_EXTRA_NAMES = "AI_EXTRA_NAMES"          # admin list of names to mask
KEY_EXTRA_VOCABULARY = "AI_EXTRA_VOCABULARY"  # admin list of words that are NOT names
KEY_BLOCK_UNMASKED = "AI_BLOCK_UNMASKED_NAMES"  # refuse calls with possible unmasked names
KEY_DRY_RUN = "AI_DRY_RUN"                # build and record requests but never send them
KEY_LOG_OUTBOUND = "AI_LOG_OUTBOUND"      # keep a record of what each request sent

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


def dry_run_enabled() -> bool:
    """Dry run: AI features run and their requests are recorded, but nothing is
    sent to the provider (no API key needed). For demonstrations and testing."""
    return _flag(KEY_DRY_RUN, False)


def log_outbound_enabled() -> bool:
    return _flag(KEY_LOG_OUTBOUND, True)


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


# ── Cache invalidation across processes ─────────────────────────────────────
# The masking caches below are plain dicts, so each process has its own. The
# brief that trips the unmasked-name refusal is generated in the Celery worker,
# while the administrator who adds the name to 'Names to mask' is in the web
# process: clearing the web process's dict left the worker masking from a copy
# up to ten minutes old, so adding a name and pressing Regenerate still failed,
# and looked as if nothing had been saved. Every process therefore stamps its
# caches with a version number kept in the shared cache (Redis) and drops them
# when it changes. The version itself is re-read at most every few seconds, so
# this does not put a round trip on the path of every masked call.
_CACHE_VERSION_KEY = "scdms:ai-privacy:v"
_VERSION_TTL = 5.0
_VERSION_CACHE: dict = {"at": 0.0, "ver": 0}


def _shared_version() -> int:
    """Current invalidation stamp, re-read at most every ``_VERSION_TTL`` seconds."""
    now = time.monotonic()
    if now - _VERSION_CACHE["at"] < _VERSION_TTL:
        return _VERSION_CACHE["ver"]
    ver = _VERSION_CACHE["ver"]
    try:
        from django.core.cache import cache

        ver = int(cache.get(_CACHE_VERSION_KEY) or 0)
    except Exception:
        # No shared cache (or a dummy one): fall back to the per-process TTLs.
        logger.debug("AI_PRIVACY | no shared cache for the masking version", exc_info=True)
    _VERSION_CACHE.update(at=now, ver=ver)
    return ver


def bump_caches() -> None:
    """Drop every process's masking caches — call after changing what is masked.

    Raises nothing: a failure here must never stop an administrator saving a
    setting, it only means the change is picked up on the usual TTL instead.
    """
    try:
        from django.core.cache import cache

        try:
            cache.incr(_CACHE_VERSION_KEY)
        except ValueError:
            # incr() needs the key to exist; timeout None so it is not evicted.
            cache.set(_CACHE_VERSION_KEY, 1, None)
    except Exception:
        logger.exception("AI_PRIVACY | could not publish a masking cache bump")
    _VERSION_CACHE.update(at=0.0, ver=_VERSION_CACHE["ver"])
    clear_caches()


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
#
# Four layers, all plain rules that run on the SCDMS server (no AI involved):
#   1. Known names — every person-name field SCDMS holds, plus an admin list.
#   2. Context — words after a title (Mr, Dr, Chief…), a label (Name:, Officer:,
#      Dear…) or written as initials + surname (J.K. Taue).
#   3. Other identifiers — dates of birth, VNPF, bank account and employee
#      numbers, addresses and villages (on top of emails, phones and IDs).
#   4. Leftover check — after masking, runs of capitalised words that are not
#      ordinary words are treated as possible names, and the call is refused
#      rather than sent (switchable: AI_BLOCK_UNMASKED_NAMES).

_EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
# Phones: +678 / 678 prefixed, "xxx xxxx" / "xxx-xxxx", or digits after a label.
# Bare 7-digit numbers are left alone — they are usually amounts or post numbers.
_PHONE_RE = re.compile(
    r"(?<![\w.-])(?:\+?678[ -]?\d{2,3}[ -]?\d{4}|\d{3}[ -]\d{4})(?![\w-])"
    r"|(?i:(?<=tel)|(?<=phone)|(?<=mobile)|(?<=contact)|(?<=ph))(?:_?(?:no|number|num))?[:.\s#]*\d[\d ]{4,10}\d(?![\w-])"
)
_ID_RE = re.compile(
    r"(?i:passport|national[\s_]*id|nid|id[\s_]*no\.?)[\s_]*(?:no\.?|number|#)?\s*:?\s*[A-Z0-9][A-Z0-9-]{4,}"
)

_MONTHS = (
    "january|february|march|april|may|june|july|august|september|october|november|december"
    "|jan|feb|mar|apr|jun|jul|aug|sep|sept|oct|nov|dec"
)
_DATE = (
    r"(?:\d{1,2}[/.-]\d{1,2}[/.-]\d{2,4}"
    r"|\d{4}-\d{2}-\d{2}"
    rf"|\d{{1,2}}(?:st|nd|rd|th)?\s+(?:{_MONTHS})\.?,?\s+\d{{4}}"
    rf"|(?:{_MONTHS})\.?\s+\d{{1,2}}(?:st|nd|rd|th)?,?\s+\d{{4}})"
)
# Layer 3: the value after the label is masked; the label stays readable.
_DOB_RE = re.compile(
    rf"(?i)\b(?:d\.?o\.?b\.?|date[\s_]+of[\s_]+birth|birth[\s_]*date|born(?:[\s_]+on)?)\s*[:\-]?\s*(?P<v>{_DATE})"
)
_VNPF_RE = re.compile(r"(?i)\bVNPF[\s_]*(?:no\.?|number|num|#)?\s*[:#]?\s*(?P<v>\d[\d -]{2,}\d)")
_ACCOUNT_RE = re.compile(
    r"(?i)\b(?:bank[\s_]+)?(?:account|acct|a/c)[\s_]*(?:no\.?|number|#)?\s*[:#]?\s*(?P<v>\d[\d -]{4,}\d)"
)
_EMPLOYEE_NO_RE = re.compile(
    r"(?i)\b(?:employee|staff|personnel|payroll)[\s_]*(?:no\.?|number|id|#)\s*[:#]?\s*(?P<v>[A-Z0-9][A-Z0-9/-]{2,})"
)
_ADDRESS_RE = re.compile(
    r"(?i:\b(?:home[\s_]+address|residential[\s_]+address|postal[\s_]+address|address|home[\s_]+village|village|home[\s_]+island))"
    r"\s*:\s*(?P<v>[^\n;]{2,80}?)(?=\s*(?:\n|;|$|\.\s))"
    r"|(?i:\b(?:resides|residing|lives|living)\s+(?:at|in))\s+(?P<v2>[A-Z][\w'’-]*(?:\s+[A-Z][\w'’-]*){0,3})"
)
_VILLAGE_RE = re.compile(r"\b(?P<v>[A-Z][a-z'’-]{2,}(?:\s+[A-Z][a-z'’-]{2,})?)\s+(?=[Vv]illage\b)")

# Layer 2: a name is one to four capitalised words (allowing O'Brien, Jean-Pierre).
_NAME_WORD = r"[A-Z][a-z'’]*(?:-[A-Z]?[a-z'’]+)*"
_NAME_RUN = rf"{_NAME_WORD}(?:\s+{_NAME_WORD}){{0,3}}"
_TITLE_RE = re.compile(
    r"\b(?:Mr|Mrs|Ms|Miss|Mme|Mlle|Dr|Hon|Honourable|Chief|Pastor|Father|Fr|Sister|Madam|Madame|"
    r"Monsieur|Sir|Rev|Reverend|Elder)\.?\s+(?P<v>" + _NAME_RUN + r")"
)
_LABEL_RE = re.compile(
    r"(?i:\b(?:name|full\s+name|officer|employee|applicant|nominee|candidate|witness|complainant|"
    r"respondent|appellant|incumbent|occupant|signed\s+by|signatory|prepared\s+by|approved\s+by|"
    r"recommended\s+by|endorsed\s+by|attention|attn|c/o|dear))\b\s*[:\-]?\s*(?P<v>" + _NAME_RUN + r")"
)
# Form answers as they appear in AI context: "  - officer_name: Kalo Bebe".
_FORM_LINE_RE = re.compile(r"(?m)^(?P<lead>[ \t]*-?[ \t]*)(?P<key>[a-z][a-z0-9_]*)[ \t]*:[ \t]*(?P<v>[^\n]{2,80}?)[ \t]*$")
_INITIALS_RE = re.compile(r"\b(?P<v>(?:[A-Z]\.\s?){1,3}[A-Z][a-z'’-]{2,})")

# A job title and a post number identify a public servant about as well as the
# name does — "the Senior Gambling Officer at [ORG_1]" is one person. Both
# arrive under labels in the forms, so they are taken by their label rather
# than guessed at.
_POSITION_RE = re.compile(
    r"(?i:\b(?:position(?:\s+title)?|post\s+title|substantive\s+position|designation|"
    r"job\s+title|title\s+of\s+(?:the\s+)?post|occupying\s+the\s+post\s+of)\b)"
    r"\s*[:\-]?\s*(?P<v>[^\n,;.]{3,60}?)(?=\s*(?:[\n,;.]|$))"
)
_POST_NUMBER_RE = re.compile(
    r"(?i:\b(?:post|position)\s+(?:number|no\.?)\b|\bp\.?\s?no\.?\b)"
    r"\s*[:\-]?\s*(?P<v>[A-Za-z0-9][A-Za-z0-9/\-]{0,19})"
)
# Form answers: "  - position_title: Senior Gambling Officer".
_POSITION_KEY_RE = re.compile(r"(?:^|_)(?:position|post|designation|job)(?:_(?:title|name|no|number))?(?:$|_)")

_TOKEN_KINDS = ("PERSON", "EMAIL", "PHONE", "ID", "DOB", "ACCOUNT", "ADDRESS", "ORG", "POSITION", "POSTNO")
_TOKEN_RE = re.compile(r"\[(" + "|".join(_TOKEN_KINDS) + r")_(\d+)\]")

# Words that look like names/usernames but must never be masked.
_STOPWORDS = {
    "admin", "system", "secretary", "chairman", "chairperson", "commission",
    "commissioner", "commissioners", "principal", "manager", "director",
    "general", "public", "service", "vanuatu", "ministry", "department",
    "officer", "senior", "acting", "female", "male", "other",
}

# Capitalised words that are ordinary in public-service text. Used by layers 2
# and 4 so that "Dear Director General" or "Public Service Commission" are not
# taken for names. The UI translations, organisation names in the database and
# the text's own lower-case words extend this at run time.
#
# The second block is the vocabulary of a scanned PSC form — job titles, pay
# and leave terms, the labels down the side of a establishment or appointment
# paper. Without it layer 4 read "Highest Qualification", "Messenger Driver"
# and "Accrued Severance Entitlement" as people, and refused the brief for 30
# of 44 papers. The trade is deliberate and already documented at the top of
# this module: a surname that is itself an ordinary word ("Driver") is one
# unknown word short of being flagged here, and is caught by the layers that
# know SCDMS's own people, form fields, titles and labels instead.
_COMMON_WORDS = set("""
a about above according act acting action actions additional administration administrative admin
advice affairs after against agency agenda agreement agriculture all allowance also amendment an and
annual appeal appendix application applications applicant appointed appointment approval approvals
approve approved april are as assessment assistant at attachment attention attorney august authority
award back bank based be because been before being below between biosecurity board branch brief budget
business but by cabinet case cases category central certificate chairperson chairman change chief
circular civil claim claims clerk code commission commissioner commissioners committee compliance
conditions confidential confirmation contract contracts copy corporate council court criteria culture
customs date dated day days dear december decision decisions delegate department deputy description
details development director disciplinary discipline division document documents draft due during
economic education effect effective efate eligible employee employees employment endorsement english
environment establishment estimate evaluation evidence executive extension february file final finance
financial first fisheries following for foreign form forms forestry french friday from fund funding
further general government grade grant group guidelines has have head health hearing held her his
hon honourable hospital hr human id if immigration implementation in information infrastructure inquiry
interim internal interview into investigation is island islands it item its january job july june
justice labour land lands law leave legal letter level lieu limited list local luganville madam
malampa malekula management manager march matter may medical meeting member members memo minister
ministry minutes monday month national new no nominated not notice november number october of office
officer officers official on one only or order organisation organization other our outcome overseas
page paper part pastor payroll penama pending pentecost performance period permanent personal
personnel plan planning police policy port position post posts president prime principal priority
private probation procedure process program programme project promotion proposal proposed province
provincial public purpose qualification qualifications re recommendation recommendations recommended
recruitment reference regional register registry regulation regulations relief report request
required research resignation resolution resources response retirement review revised salary sanma
santo saturday schedule scheme secretary section security senior september service services shefa
sick sir staff standard statement status structure sub subject submission submissions summary sunday
supervisor support tafea tanna team technical temporary term terms the their this thursday title to
torba total trade training transfer transport travel treasury tuesday under unit units update urgent
vacancy vanuatu vila village visa vocational water wednesday week which with women work works year
yes youth
accrued acquittal activity actual add additionally address adjustment advertised advertisement age
allowances amount amounts annum applied apply appointing arrangement arrears assistance attached
attendance australian available balance basic benefit benefits bond bonus breach candidate candidates
capacity certified cessation chart claim clerical commencement commenced competency completed
completion compliance conduct confirmation contract contracted contribution cost costs criteria
current date dates day days deduction department deputy description designation diploma director
disciplinary discipline dismissal driver due duties duty education effective eligibility eligible
employee employer employment end endorsed engagement entitlement entitlements essential established
establishment evidence examination executive existing expenditure experience expiry extension female
field finance financial first fiscal following form former forms full function functions gazette
general grade gross gratuity group guidelines health held highest hours house housing human identity
immigration increment indicate information institute institution insurance interview job justification
knowledge label labour leave letter level licence line list local location machine maintenance male
management manager married matter maximum medical meeting member members memo minimum minister ministry
month monthly name national nature net new notice number objective obligation office officer official
operational order organisation organisational other outcome overtime page paid part particulars party
pay payment pending pension period permanent person personal personnel place plan please policy
portfolio position post posts preferred present previous principal prior private probation procedure
procedures process procurement professional programme project promotion proposal proposed provided
provision public purpose qualifications quarter range rank rate rates reason reasons receipt received
recommendation recommended record records recruitment reference referral refund region register
registration regulation regulations relevant remuneration rename report reports representative request
requested requirement requirements resource responsibilities responsibility result results resume
return returns role salaries sample scale school schools scope seniority serve served severance sex
signature signed skills social specialist specified staffing standing start statutory step stop
subdivision subsequent substantive successful summary superannuation supervision supply surname
suspension table tally task tasks tax teacher teaching tenure termination tertiary time total trainee
transferred type unit university unserved vacant valid value various verification wage wages welfare
whether within without worker working written years zone
mr mrs ms miss mme mlle dr fr rev reverend elder father sister monsieur madame
""".split())

_NAMES_CACHE: dict = {"at": 0.0, "regex": None, "ver": -1}
_NAMES_TTL = 300.0
_VOCAB_CACHE: dict = {"at": 0.0, "words": None, "base": None, "ver": -1}
_VOCAB_TTL = 600.0
_ORG_CACHE: dict = {"at": 0.0, "regex": None, "ver": -1}
_ORG_TTL = 300.0

# Layer 1 sources: (app_label.Model, fields holding a person's name).
_NAME_FIELDS = (
    ("tracker.PSCForm37Data", ("proposed_employee_name", "director_name", "dg_name", "secretary_name")),
    ("tracker.FormSectionSignature", ("signer_name",)),
    ("tracker.Submission", ("dg_approval_name",)),
    ("tracker.DeadlineReminderDraft", ("recipient_name",)),
    ("tracker.MinuteAgendaIntake", ("action_officer",)),
    ("tracker.RestructureSubmissionData", ("director_name", "dg_name")),
    ("tracker.ODURestructureChecklist", ("odu_officer_assigned", "verifying_officer_name", "manager_verifier_name")),
    ("tracker.ODURestructureBoardPaper", ("action_officer",)),
    ("tracker.IPDUBoardPaper", ("action_officer",)),
)
# Dynamic form answers (PSCFormResponse / SubmissionChecklistResponse .data):
# a key that names a person, and not one that names a place, body or post.
_PERSON_KEY_RE = re.compile(
    r"(?:^|_)(?:name|full_name|officer|employee|applicant|nominee|candidate|witness|incumbent|"
    r"occupant|signatory|recommended|eligible|acting)(?:$|_)"
)
_NOT_PERSON_KEY_RE = re.compile(
    r"department|ministry|position|title|unit|school|agency|organi|company|bank|village|island|"
    r"province|post|file|document|form|course|institution|country|place|venue|project|program"
)


def _add_name(names: set[str], value, *, parts: bool = True) -> None:
    value = re.sub(r"\s+", " ", str(value or "")).strip(" .,;:()")
    if not value or len(value) > 80 or any(ch.isdigit() for ch in value):
        return
    names.add(value)
    if parts:
        for part in value.split(" "):
            part = part.strip(".,;:()")
            if len(part) >= 5:
                names.add(part)


def extra_names() -> list[str]:
    """Names an administrator has listed for masking (one per line or comma-separated)."""
    raw = _setting(KEY_EXTRA_NAMES, "") or ""
    return [n.strip() for n in re.split(r"[\n,;]+", raw) if n.strip()]


def extra_vocabulary() -> list[str]:
    """Words an administrator has listed as ordinary words, not names.

    Layer 4 flags runs of capitalised words it cannot account for, and scanned
    PSC forms are full of them: job titles and form labels such as "Highest
    Qualification", "Messenger Driver" or "Salary Grade" read exactly like a
    person's name to a rule that only knows which words are ordinary. Listing
    them here tells the detector they are ordinary words, which is the opposite
    of listing them as names to mask — a name's words are *dropped* from the
    vocabulary, so masking a job title would make the detector fire on every
    other paper that uses those words, and blank them out of the briefs.
    """
    raw = _setting(KEY_EXTRA_VOCABULARY, "") or ""
    return [w.strip() for w in re.split(r"[\n,;]+", raw) if w.strip()]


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

    from django.apps import apps

    for label, fields in _NAME_FIELDS:
        try:
            model = apps.get_model(label)
            for row in model.objects.values_list(*fields).iterator():
                for value in row:
                    _add_name(names, value)
        except Exception:
            logger.exception("AI_PRIVACY | could not load names from %s", label)

    for label in ("tracker.PSCFormResponse", "tracker.SubmissionChecklistResponse"):
        try:
            model = apps.get_model(label)
            for data in model.objects.values_list("data", flat=True).iterator():
                if not isinstance(data, dict):
                    continue
                for key, value in data.items():
                    k = str(key).lower()
                    if isinstance(value, str) and _PERSON_KEY_RE.search(k) and not _NOT_PERSON_KEY_RE.search(k):
                        _add_name(names, value)
        except Exception:
            logger.exception("AI_PRIVACY | could not load names from %s", label)

    for value in extra_names():
        _add_name(names, value, parts=False)

    return {n for n in names if n.lower() not in _STOPWORDS and n.lower() not in _COMMON_WORDS and len(n) >= 3}


def _known_org_strings() -> set[str]:
    """Ministry, department and unit names, plus ministry codes.

    A single-word name that is also an ordinary word — a unit called
    "Compliance", say — is left out on purpose. Masking it everywhere would
    chew through sentences that have nothing to do with that unit, and the
    result reads worse than it protects.
    """
    orgs: set[str] = set()

    def _add(value) -> None:
        text = re.sub(r"\s+", " ", str(value or "")).strip(" .,;:()")
        if len(text) < 4:
            return
        if " " not in text and (text.lower() in _STOPWORDS or text.lower() in _COMMON_WORDS):
            return
        orgs.add(text)

    try:
        from ..models import Department, Ministry, Unit

        for name, code in Ministry.objects.values_list("name", "code"):
            _add(name)
            _add(code)
        for name in Department.objects.values_list("name", flat=True):
            _add(name)
        for name in Unit.objects.values_list("name", flat=True):
            _add(name)
    except Exception:
        logger.exception("AI_PRIVACY | could not load organisation names")
    return orgs


def _orgs_regex():
    """Organisations change about once a year, so the TTL carries them; the
    shared version is honoured too so an admin save refreshes every process."""
    now = time.monotonic()
    ver = _shared_version()
    if _ORG_CACHE["ver"] == ver and now - _ORG_CACHE["at"] < _ORG_TTL:
        return _ORG_CACHE["regex"]
    orgs = _known_org_strings()
    regex = None
    if orgs:
        alt = "|".join(re.escape(n) for n in sorted(orgs, key=len, reverse=True))
        regex = re.compile(rf"(?<![A-Za-z0-9])(?:{alt})(?![A-Za-z0-9])", re.IGNORECASE)
    _ORG_CACHE.update(at=now, regex=regex, ver=ver)
    return regex


def _names_regex():
    now = time.monotonic()
    ver = _shared_version()
    if _NAMES_CACHE["ver"] == ver and now - _NAMES_CACHE["at"] < _NAMES_TTL:
        return _NAMES_CACHE["regex"]
    names = _known_name_strings()
    regex = None
    if names:
        alt = "|".join(re.escape(n) for n in sorted(names, key=len, reverse=True))
        # Letters and digits either side, not \w: an underscore is a word
        # character, so \b put no boundary between a name and what followed it
        # in a file name, and "Request for Leave Payout for Jack Lowane_MTC"
        # went out with the name in it although it was on the mask list.
        regex = re.compile(rf"(?<![A-Za-z0-9])(?:{alt})(?![A-Za-z0-9])", re.IGNORECASE)
    _NAMES_CACHE.update(at=now, regex=regex, ver=ver)
    return regex


def base_vocabulary() -> set[str]:
    """Alias kept for callers that mean "the vocabulary, uninfluenced by the
    names list" — nothing takes words out of it any more; see ``_vocabulary``."""
    return _vocabulary()


def _vocabulary() -> set[str]:
    """Lower-case words that are not names: built-ins, UI text and organisation names.

    Every word of every listed name used to be struck out of this set, on the
    reasoning that a name is a name even where it is also an ordinary word.
    The cost was out of all proportion: the list is built one refused brief at
    a time from whatever the refusal named, and on a scanned PSC form that is
    usually a person welded to the labels around them — "Minnie Kumbahnetes
    Position Title Corrections Officers Department Correctional Ministry
    Youth". Each such entry took "position", "title", "officers", "department",
    "ministry" and "youth" out of the ordinary-word vocabulary for every paper
    in the system, so the detector fired on more and more papers and each new
    refusal added more labels. By December 2026 that had blocked the brief for
    30 of 44 papers.

    Nothing is lost by leaving the set alone: a listed name is masked by the
    names rule before layer 4 ever looks at the text, so it cannot be a
    leftover. The discard only ever helped with unlisted variants of a listed
    name, and it cost the vocabulary itself.
    """
    now = time.monotonic()
    ver = _shared_version()
    if (
        _VOCAB_CACHE.get("words") is not None
        and _VOCAB_CACHE["ver"] == ver
        and now - _VOCAB_CACHE["at"] < _VOCAB_TTL
    ):
        return _VOCAB_CACHE["words"]
    words = set(_COMMON_WORDS) | set(_STOPWORDS)
    try:
        from pathlib import Path

        from django.conf import settings

        bundles = Path(settings.BASE_DIR) / "locale_bundles"
        for path in bundles.glob("*.json"):
            words.update(w.lower() for w in re.findall(r"[A-Za-z][a-z'’]+", path.read_text(encoding="utf-8")))
    except Exception:
        logger.exception("AI_PRIVACY | could not read UI text for the vocabulary")
    try:
        from django.apps import apps

        for label in ("tracker.Ministry", "tracker.Department", "tracker.Unit", "tracker.PSCFormType",
                      "tracker.FormCategory", "tracker.PublicHoliday"):
            for name in apps.get_model(label).objects.values_list("name", flat=True).iterator():
                words.update(w.lower() for w in re.findall(r"[A-Za-z][a-z'’]+", name or ""))
    except Exception:
        logger.exception("AI_PRIVACY | could not read organisation names for the vocabulary")
    for phrase in extra_vocabulary():
        words.update(w.lower() for w in re.findall(r"[A-Za-z][a-z'’]+", phrase))
    _VOCAB_CACHE.update(at=now, words=words, base=words, ver=ver)
    return words


def clear_caches() -> None:
    """Drop this process's caches. Use ``bump_caches`` to reach every process."""
    _REF_CACHE.update(at=0.0, regex=None)
    _NAMES_CACHE.update(at=0.0, regex=None, ver=-1)
    _VOCAB_CACHE.update(at=0.0, words=None, base=None, ver=-1)
    _ORG_CACHE.update(at=0.0, regex=None, ver=-1)
    _VERSION_CACHE.update(at=0.0)


def block_unmasked_enabled() -> bool:
    return _flag(KEY_BLOCK_UNMASKED, True)


# The phrase that identifies this refusal wherever it ends up stored — the brief
# writes its failure into ai_brief_summary as prose, and the paper's own screen
# needs to know that this particular failure is the one it can offer to fix.
UNMASKED_MARKER = "what look like people's names that SCDMS could not hide"

UNMASKED_MESSAGE = (
    "Not sent to the AI service: this text contains " + UNMASKED_MARKER + " ({examples}). "
    "An administrator can add them to 'Names to mask' under System configuration → "
    "AI Features; or remove them and try again."
)


def is_unmasked_name_refusal(text: str | None) -> bool:
    """True if this failure text is the unmasked-name refusal."""
    return bool(text) and UNMASKED_MARKER in text

_CAP_RUN_RE = re.compile(rf"(?<![\w\[])({_NAME_WORD}(?:[ \t]+{_NAME_WORD})+)")


# Two or more spaces mean separate fields on a flattened form, not one phrase:
# document text arrives with labels and values run together, which is how
# "Norry Esau  Position Title Senior Gambling Officer  Post Number" came back as
# a single candidate name. The run is still judged as a whole first, so nothing
# stops being blocked — the split only reports it in the units an administrator
# can act on.
_FIELD_GAP_RE = re.compile(r"[ \t]{2,}")


def _is_possible_name(phrase: str, vocab: set[str], lower_in_text: set[str]) -> bool:
    unknown = [
        w for w in phrase.split()
        if len(w) >= 3
        and w.lower().strip("'’") not in vocab
        and w.lower() not in lower_in_text
        and not all(part.lower() in vocab for part in w.split("-"))
    ]
    return len(unknown) >= 2


def possible_names(text: str) -> list[str]:
    """Layer 4: runs of two or more capitalised words with at least two that are not
    ordinary words (and not used in lower case elsewhere in the same text)."""
    if not text:
        return []
    vocab = _vocabulary()
    lower_in_text = {w for w in re.findall(r"\b[a-z][a-z'’]+\b", text)}
    found: list[str] = []
    for m in _CAP_RUN_RE.finditer(text):
        run = m.group(1)
        if not _is_possible_name(run, vocab, lower_in_text):
            continue
        # Prefer the individual fields; fall back to the whole run when the
        # evidence only holds across them, so a name can never slip through.
        parts = [
            seg for seg in (p.strip() for p in _FIELD_GAP_RE.split(run))
            if seg and _is_possible_name(seg, vocab, lower_in_text)
        ]
        for name in (parts or [run]):
            if name not in found:
                found.append(name)
    # Exact duplicates only. Dropping a candidate because a shorter one is
    # contained in it looks tidier and quietly loses a name: masking "Norry Esau"
    # leaves "Norry Esau Kalsakau" with one capitalised word, too few to be
    # flagged again, so the surname would go out unmasked.
    return found


def add_extra_names(names: Iterable[str]) -> list[str]:
    """Add names to the administrator's 'Names to mask' list; return those added.

    Read-modify-write on the one setting rather than a blind overwrite, so two
    administrators adding a name at the same moment do not wipe each other's.
    Bumps the masking caches, so the next call in any process — the Celery
    worker that generates the brief included — masks with the new list.
    """
    from django.db import transaction

    from ..models import SystemSetting

    cleaned: list[str] = []
    for raw in names:
        name = re.sub(r"\s+", " ", str(raw or "")).strip(" \t,.;:")
        if name and name not in cleaned:
            cleaned.append(name)
    if not cleaned:
        return []

    with transaction.atomic():
        setting, _ = SystemSetting.objects.select_for_update().get_or_create(key=KEY_EXTRA_NAMES)
        existing = [n.strip() for n in re.split(r"[\n,;]+", setting.value or "") if n.strip()]
        known = {n.lower() for n in existing}
        added = [n for n in cleaned if n.lower() not in known]
        if added:
            setting.value = "\n".join(existing + added)
            setting.save()
    if added:
        bump_caches()
    return added


def add_extra_vocabulary(words: Iterable[str]) -> list[str]:
    """Add phrases to the administrator's 'Words that are not names' list.

    Same read-modify-write and cache bump as ``add_extra_names``; the two lists
    pull in opposite directions, so a phrase already listed as a name is left
    alone here rather than being quietly contradicted.
    """
    from django.db import transaction

    from ..models import SystemSetting

    named = {n.lower() for n in extra_names()}
    cleaned: list[str] = []
    for raw in words:
        word = re.sub(r"\s+", " ", str(raw or "")).strip(" \t,.;:")
        if word and word.lower() not in named and word not in cleaned:
            cleaned.append(word)
    if not cleaned:
        return []

    with transaction.atomic():
        setting, _ = SystemSetting.objects.select_for_update().get_or_create(key=KEY_EXTRA_VOCABULARY)
        existing = [w.strip() for w in re.split(r"[\n,;]+", setting.value or "") if w.strip()]
        known = {w.lower() for w in existing}
        added = [w for w in cleaned if w.lower() not in known]
        if added:
            setting.value = "\n".join(existing + added)
            setting.save()
    if added:
        bump_caches()
    return added


def replace_extra_names(names: Iterable[str]) -> None:
    """Rewrite the 'Names to mask' list wholesale (used when tidying it)."""
    from ..models import SystemSetting

    cleaned: list[str] = []
    for raw in names:
        name = re.sub(r"\s+", " ", str(raw or "")).strip(" \t,.;:")
        if name and name.lower() not in {n.lower() for n in cleaned}:
            cleaned.append(name)
    setting, _ = SystemSetting.objects.get_or_create(key=KEY_EXTRA_NAMES)
    setting.value = "\n".join(cleaned)
    setting.save()
    bump_caches()


def tidy_extra_names(*, corpus: Iterable[str], min_papers: int = 3) -> dict:
    """Take the form labels back out of 'Names to mask'.

    The list is added to one refused brief at a time, and what gets added is
    whatever the refusal named — on a scanned form that is usually a person
    welded to the labels around them, or no person at all ("Accrued Leave
    Payouts", "Corrections Officers", "Department Department"). Every word of
    a listed name stops counting as an ordinary word, so each of those entries
    makes the detector fire on more papers, and blanks ordinary words out of
    the briefs that do get through.

    Returns what moved, and changes nothing until the caller is happy: pass
    ``apply=False``-style use by reading the dict and discarding it.
    """
    listed = extra_names()
    # Entries are left exactly as the administrator wrote them: an entry that
    # names a person stays whole, because trimming it down to the part this
    # rule cannot account for ("Kalo Ben" to "Kalo") would quietly stop
    # masking the rest of their name. Only entries with no person in them at
    # all are moved.
    kept, moved = classify_candidates(
        listed, corpus=corpus, min_papers=min_papers, vocab=base_vocabulary(), trim=False,
    )
    unchanged = [n for n in listed if n in kept]
    trimmed = [n for n in kept if n not in listed]
    return {"keep": kept, "move_to_vocabulary": moved, "unchanged": unchanged, "trimmed": trimmed}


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

    def _sub_group(self, regex: re.Pattern, kind: str, text: str, *, check=None) -> str:
        """Replace only the named value group(s) of each match, keeping the label."""

        def repl(m: re.Match) -> str:
            whole = m.group(0)
            for name in ("v", "v2"):
                if name in m.re.groupindex and m.group(name):
                    value = m.group(name)
                    if check is not None and not check(value):
                        return whole
                    start = m.start(name) - m.start(0)
                    return whole[:start] + self._token(kind, value) + whole[start + len(value):]
            return whole

        return regex.sub(repl, text)

    def _looks_like_name(self, value: str) -> bool:
        vocab = _vocabulary()
        return any(w.lower().strip(".") not in vocab for w in value.split() if len(w.strip(".")) >= 2)

    def _mask_person_form_answers(self, text: str) -> str:
        """A form answer whose key names a person ("officer_name: Kalo Bebe") is a
        name even if SCDMS has not learned it yet (the name list refreshes every
        few minutes)."""

        def repl(m: re.Match) -> str:
            key, value = m.group("key"), m.group("v")
            if not _PERSON_KEY_RE.search(key) or _NOT_PERSON_KEY_RE.search(key):
                return m.group(0)
            if _TOKEN_RE.fullmatch(value.strip()) or any(ch.isdigit() for ch in value):
                return m.group(0)
            if not re.fullmatch(_NAME_RUN, value) or not self._looks_like_name(value):
                return m.group(0)
            start = m.start("v") - m.start(0)
            whole = m.group(0)
            return whole[:start] + self._token("PERSON", value) + whole[start + len(value):]

        return _FORM_LINE_RE.sub(repl, text)

    def _mask_position_form_answers(self, text: str) -> str:
        """A form answer whose key names a post ("position_title: Senior Gambling
        Officer", "post_number: 1234") is as identifying as the name beside it."""

        def repl(m: re.Match) -> str:
            key, value = m.group("key"), m.group("v")
            if not _POSITION_KEY_RE.search(key):
                return m.group(0)
            if _TOKEN_RE.fullmatch(value.strip()):
                return m.group(0)
            kind = "POSTNO" if ("no" in key or "number" in key) else "POSITION"
            start = m.start("v") - m.start(0)
            whole = m.group(0)
            return whole[:start] + self._token(kind, value) + whole[start + len(value):]

        return _FORM_LINE_RE.sub(repl, text)

    def mask(self, text: str | None) -> str:
        if not text or not self.enabled:
            return text or ""
        out = _EMAIL_RE.sub(lambda m: self._token("EMAIL", m.group(0)), text)
        # Layer 3 — labelled identifiers (before phones, so their digits aren't split).
        out = self._sub_group(_DOB_RE, "DOB", out)
        out = self._sub_group(_VNPF_RE, "ID", out)
        out = self._sub_group(_ACCOUNT_RE, "ACCOUNT", out)
        out = self._sub_group(_EMPLOYEE_NO_RE, "ID", out)
        out = self._sub_group(_POST_NUMBER_RE, "POSTNO", out)
        out = _ID_RE.sub(lambda m: self._token("ID", m.group(0)), out)
        out = _PHONE_RE.sub(lambda m: self._token("PHONE", m.group(0)), out)
        out = self._sub_group(_ADDRESS_RE, "ADDRESS", out)
        out = self._sub_group(_VILLAGE_RE, "ADDRESS", out, check=self._looks_like_name)
        # Organisations and posts, before the name layers: a masked ministry can
        # then never be read as a person's name, and the job title beside a name
        # goes with it. "The Senior Gambling Officer at the Ministry of X" names
        # one person as surely as the name does.
        orgs = _orgs_regex()
        if orgs is not None:
            out = orgs.sub(lambda m: self._token("ORG", m.group(0)), out)
        out = self._mask_position_form_answers(out)
        out = self._sub_group(_POSITION_RE, "POSITION", out)
        # Layer 1 — names SCDMS knows.
        names = _names_regex()
        if names is not None:
            out = names.sub(lambda m: self._token("PERSON", m.group(0)), out)
        # Layer 2 — names given away by their context.
        out = self._mask_person_form_answers(out)
        out = self._sub_group(_TITLE_RE, "PERSON", out, check=self._looks_like_name)
        out = self._sub_group(_LABEL_RE, "PERSON", out, check=self._looks_like_name)
        out = self._sub_group(_INITIALS_RE, "PERSON", out)
        return out

    def leftovers(self, *masked_texts: str) -> list[str]:
        """Layer 4: possible names still present after masking."""
        if not self.enabled or not block_unmasked_enabled():
            return []
        found: list[str] = []
        for t in masked_texts:
            for name in possible_names(t or ""):
                if name not in found:
                    found.append(name)
        return found

    def mask_all(self, *texts: str) -> list[str]:
        """Mask several outgoing texts and refuse if any possible name is left.

        Raises EgressBlocked. Only a count is logged, never the names."""
        masked = [self.mask(t) for t in texts]
        left = self.leftovers(*masked)
        if left:
            logger.warning("AI_PRIVACY | blocked: %d possible unmasked name(s)", len(left))
            examples = ", ".join(left[:5]) + ("…" if len(left) > 5 else "")
            raise EgressBlocked(UNMASKED_MESSAGE.format(examples=examples))
        return masked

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

    @property
    def counts(self) -> dict[str, int]:
        return dict(self._counts)


# ── record of what leaves ───────────────────────────────────────────────────

DRY_RUN_MESSAGE = (
    "Dry run: nothing was sent to the AI service. An administrator can see exactly "
    "what would have been sent under System configuration → AI outbound log."
)


def _caller_feature() -> str:
    """The AI module that made the request (first frame outside the client)."""
    import inspect

    for frame in inspect.stack()[2:12]:
        mod = frame.frame.f_globals.get("__name__", "")
        if mod.startswith("tracker.") and mod not in (__name__, "tracker.ai.claude_client"):
            return f"{mod.rsplit('.', 1)[-1]}.{frame.function}"[:96]
    return ""


def record_outbound(*, status: str, system: str = "", user: str = "", reason: str = "",
                    model: str = "", masker: "Masker | None" = None, reply: str = "",
                    images: int = 0) -> None:
    """Keep a record of one request. Never raises: recording must not break AI."""
    if not log_outbound_enabled():
        return
    try:
        from ..models import AIOutboundRecord

        AIOutboundRecord.objects.create(
            feature=_caller_feature(), model_id=model or "", status=status, reason=reason or "",
            system_text=system or "", user_text=user or "", reply_text=reply or "",
            images_count=images, masked_counts=masker.counts if masker else {},
        )
    except Exception:
        logger.exception("AI_PRIVACY | could not record an outbound request")


def blocked_name_candidates(*texts: str) -> list[str]:
    """Possible names that would still be readable after masking these texts.

    What ``Masker.mask_all`` refuses on, returned as a list instead of a
    sentence, so the officer looking at a refused brief can be shown the
    candidates and an administrator can act on them one by one.
    """
    masker = Masker(enabled=True)
    found: list[str] = []
    for text in texts:
        for name in possible_names(masker.mask(text or "")):
            if name not in found:
                found.append(name)
    return found


def classify_candidates(
    candidates: Iterable[str], *, corpus: Iterable[str], min_papers: int = 3,
    vocab: set[str] | None = None, trim: bool = True,
) -> tuple[list[str], list[str]]:
    """Split blocked candidates into (names to mask, words that are not names).

    Layer 4 cannot tell "Norry Esau" from "Highest Qualification": both are
    runs of capitalised words it has no vocabulary for. Going through them by
    hand is fine for one paper and hopeless for sixty, so this reads the answer
    off the corpus the papers themselves make up:

    * a word written in lower case somewhere in the corpus is an ordinary word
      — nobody writes a person's name that way in the middle of a sentence;
    * a word that recurs, capitalised, across ``min_papers`` or more different
      papers is a form label or a job title, not somebody who happens to appear
      in all of them.

    A phrase is a name unless every word that layer 4 could not account for
    clears one of those two tests, so the doubtful case is always masked.
    """
    vocab = _vocabulary() if vocab is None else vocab
    lowercase_anywhere: set[str] = set()
    papers_with_word: dict[str, int] = {}
    for text in corpus:
        if not text:
            continue
        lowercase_anywhere.update(re.findall(r"\b[a-z][a-z'’]+\b", text))
        for word in {w.lower() for w in re.findall(r"\b[A-Z][a-zA-Z'’]+\b", text)}:
            papers_with_word[word] = papers_with_word.get(word, 0) + 1

    def _ordinary(word: str) -> bool:
        low = word.lower().strip("'’")
        if low in vocab or low in lowercase_anywhere:
            return True
        return papers_with_word.get(low, 0) >= min_papers

    names: list[str] = []
    not_names: list[str] = []
    for phrase in candidates:
        phrase = (phrase or "").strip()
        if not phrase:
            continue
        words = phrase.split()
        carries = [
            i for i, w in enumerate(words)
            if len(w) >= 3 and w.lower().strip("'’") not in vocab and not _ordinary(w)
        ]
        if not carries:
            if phrase not in not_names:
                not_names.append(phrase)
            continue
        # Trim the form labels off each end and keep the name itself. A
        # candidate off a scanned form is often a name welded to the labels
        # around it ("Chris Hari Minist Date Received"), and masking the whole
        # phrase would drop "date" and "received" from the ordinary-word
        # vocabulary for every other paper. Words between the first and last
        # unaccounted-for word stay, so "Anjoy Aru Ben Fred" is not cut down.
        kept = " ".join(words[carries[0]: carries[-1] + 1]) if trim else phrase
        if kept not in names:
            names.append(kept)
    return names, not_names


def preview(text: str) -> dict:
    """What would leave SCDMS for this text: the masked version, what each token
    stands for, any possible names left, and whether the request would be refused."""
    masker = Masker(enabled=True)
    masked = masker.mask(text or "")
    left = possible_names(masked)
    sensitive = None
    try:
        check_egress([text or ""])
    except EgressBlocked as exc:
        sensitive = str(exc)
    blocked = bool(sensitive) or (bool(left) and block_unmasked_enabled())
    return {
        "original": text or "",
        "sent": "" if blocked else masked,
        "masked": masked,
        "tokens": [{"token": t, "original": o} for t, o in masker._by_token.items()],
        "counts": masker.counts,
        "possible_names": left,
        "blocked": blocked,
        "reason": sensitive or (UNMASKED_MESSAGE.format(examples=", ".join(left[:5])) if blocked else ""),
    }
