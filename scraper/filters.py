"""Rules that decide which jobs are kept: title, location, fintech relevance, experience."""

from __future__ import annotations

import html
import re

# --------------------------------------------------------------------------
# Titles
# --------------------------------------------------------------------------

# (label, pattern) pairs, checked in order. The first match gives the role type.
ROLE_PATTERNS: list[tuple[str, re.Pattern]] = [
    ("Associate Product Manager", re.compile(r"\bassociate\s+product\s+manager\b|\bapm\b|\bassociate\s+pm\b")),
    ("Associate Product Owner", re.compile(r"\bassociate\s+product\s+owner\b")),
    ("Junior PM / PM-1", re.compile(
        r"\bjunior\s+product\s+(manager|owner)\b"
        r"|\bproduct\s+manager[\s\-]*(i|1)\b(?![\-\s]*i)"
        r"|\bpm[\s\-]?1\b"
        r"|\bassistant\s+product\s+manager\b"
    )),
    ("Product Associate", re.compile(r"\bproduct\s+associate\b")),
    ("Product Analyst", re.compile(r"\bproduct\s+analyst\b|\banalyst,?\s*[\-–]?\s*product\b")),
    ("Specialist, Product Management", re.compile(
        r"\bspecialist,?\s*[\-–]?\s*product\s+management\b|\bproduct\s+management\s+specialist\b"
    )),
    ("Assistant Manager, Product", re.compile(
        r"\bassistant\s+manager\b.{0,25}\bproduct\b|\bproduct\b.{0,25}\bassistant\s+manager\b"
    )),
    ("Product Mgmt Associate", re.compile(
        r"\bproduct\s+management\b.{0,25}\bassociate\b"
        r"|\bassociate\b.{0,25}\bproduct\s+management\b"
        r"|\bproduct\s+manager,?\s*[\-–]?\s*associate\b"
        r"|\bassociate\s*[\-–,]\s*product\b"
    )),
]

# Seniority or function words that rule a title out.
EXCLUDE_TITLE = re.compile(
    r"\b(senior|sr\.?|lead|principal|staff|head|director|vp|vice\s+president|avp|chief|"
    r"intern|internship|apprentice|"
    r"marketing|designer|design|engineer|engineering|developer|sales|recruiter|"
    r"account\s+executive|counsel|legal)\b"
    r"|\bproduct\s+manager\s*[\-–]?\s*(ii|iii|iv|2|3)\b"
    r"|\bapm\s*[\-–]?\s*(ii|2)\b(?!.*\bassociate\b)"  # keep "Associate Product Manager II"
)


def classify_title(title: str) -> str | None:
    """Return the role type for an early-career product title, or None to drop it."""
    t = " " + re.sub(r"\s+", " ", title.lower()) + " "
    # "Associate Product Manager II" / "APM-II" are still early-career; allow them.
    if re.search(r"\bassociate\s+product\s+manager\b", t):
        if re.search(r"\b(senior|sr\.?|lead|principal|staff|head|director|intern|internship)\b", t):
            return None
        return "Associate Product Manager"
    if EXCLUDE_TITLE.search(t):
        return None
    for label, pattern in ROLE_PATTERNS:
        if pattern.search(t):
            return label
    return None


GENERIC_PM = re.compile(r"\bproduct\s+(manager|management|owner)\b|\bproduct\s*[\-–]\s*\w")
EARLY_BY_EXPERIENCE = "Product Manager (≤2 yrs asked)"
MAX_MIN_YEARS = 2


def min_years(experience: str) -> float | None:
    """Lower bound in years of an extracted experience string ('1–3 yrs' -> 1, '6–18 months' -> 0.5)."""
    m = re.match(r"(\d+(?:\.\d+)?)", experience or "")
    if not m:
        return None
    n = float(m.group(1))
    return n / 12 if "month" in experience else n


def classify_generic_pm(title: str, experience: str) -> str | None:
    """A plain 'Product Manager' title counts as early-career when the posting asks for 2 years or less."""
    t = " " + re.sub(r"\s+", " ", title.lower()) + " "
    if not GENERIC_PM.search(t) or EXCLUDE_TITLE.search(t):
        return None
    if re.search(r"\b(group|manager,?\s+product|product\s+(lead|head))\b", t):
        return None
    lo = min_years(experience)
    if lo is None or lo > MAX_MIN_YEARS:
        return None
    return EARLY_BY_EXPERIENCE


# --------------------------------------------------------------------------
# Locations
# --------------------------------------------------------------------------

INDIA_MARKERS = re.compile(
    r"\b(india|bharat|bengaluru|bangalore|mumbai|navi\s+mumbai|thane|pune|gurugram|gurgaon|"
    r"noida|greater\s+noida|delhi|new\s+delhi|ncr|hyderabad|chennai|kolkata|ahmedabad|"
    r"jaipur|kochi|cochin|trivandrum|thiruvananthapuram|indore|chandigarh|mohali|"
    r"coimbatore|vadodara|baroda|bhubaneswar|nagpur|lucknow|mangaluru|mangalore|mysuru|"
    r"mysore|surat|vizag|visakhapatnam|goa|kharadi|hinjewadi|whitefield|"
    r"maharashtra|karnataka|telangana|tamil\s+nadu|haryana|uttar\s+pradesh|gujarat|kerala)\b"
)

REMOTE_MARKERS = re.compile(r"\b(remote|anywhere|worldwide|work\s+from\s+home|wfh|distributed|fully\s+remote)\b")

# Regions that make a remote role open to someone in India.
OPEN_REGIONS = re.compile(r"\b(worldwide|anywhere|global|globally|apac|asia|asia[\s\-]pacific|south\s+asia|emerging\s+markets)\b")

# Other countries/regions: a remote role limited to these is not open to India.
OTHER_REGIONS = re.compile(
    r"\b(us|usa|u\.s\.|united\s+states|america|north\s+america|canada|uk|u\.k\.|united\s+kingdom|"
    r"england|london|ireland|europe|european|eu|emea|eea|germany|france|spain|portugal|italy|"
    r"netherlands|poland|romania|sweden|denmark|norway|finland|switzerland|austria|belgium|"
    r"latam|latin\s+america|brazil|mexico|argentina|colombia|chile|australia|new\s+zealand|"
    r"singapore|philippines|indonesia|malaysia|vietnam|thailand|japan|korea|china|hong\s+kong|"
    r"taiwan|uae|dubai|saudi|israel|turkey|nigeria|kenya|south\s+africa|egypt|pakistan|"
    r"bangladesh|sri\s+lanka|cet|est|pst|cst|gmt[+\-]?\d*)\b"
)

INDIA = "India"
INDIA_REMOTE = "India – Remote"
GLOBAL_REMOTE = "Global remote"


def classify_location(texts: list[str], remote_flag: bool | None = None) -> str | None:
    """Decide whether a job is in India, remote from India, or global remote.

    `texts` holds every location string the source gives (city, country, region,
    workplace type). Returns None when the job is elsewhere.
    """
    joined = " | ".join(t for t in texts if t).lower()
    # Sources that give ISO country codes are expected to pass "India" for "IN".
    india = bool(INDIA_MARKERS.search(joined))
    remote = bool(remote_flag) or bool(REMOTE_MARKERS.search(joined))
    if india and remote:
        return INDIA_REMOTE
    if india:
        return INDIA
    if remote:
        if OPEN_REGIONS.search(joined):
            return GLOBAL_REMOTE
        if OTHER_REGIONS.search(joined):
            return None
        # Remote with no country named at all.
        return GLOBAL_REMOTE
    return None


# --------------------------------------------------------------------------
# Fintech relevance (only for aggregator sources; curated companies are fintech already)
# --------------------------------------------------------------------------

FINTECH_TERMS = re.compile(
    r"\b(fintech|fin[\s\-]tech|payments?|payment\s+gateway|upi|neft|imps|rtgs|swift|iso\s*20022|"
    r"bank|banking|neobank|nbfc|lending|loans?|credit|cards?|issuing|acquiring|merchant|"
    r"wealth|wealthtech|invest(ing|ment)s?|brokerage|broking|trading|stocks?|mutual\s+funds?|"
    r"insurance|insurtech|kyc|aml|fraud|risk|compliance|regtech|wallet|remittance|"
    r"cross[\s\-]border|fx|forex|treasury|ledger|reconciliation|settlement|crypto|"
    r"stablecoin|blockchain|financial\s+services|bfsi|capital\s+markets)\b"
)


def is_fintech(*texts: str) -> bool:
    """True when two or more distinct fintech terms appear, or 'fintech' itself does."""
    joined = " ".join(t for t in texts if t).lower()
    if re.search(r"\bfin[\s\-]?tech\b", joined):
        return True
    hits = {m.group(0) for m in FINTECH_TERMS.finditer(joined)}
    return len(hits) >= 2


# --------------------------------------------------------------------------
# Experience
# --------------------------------------------------------------------------

_NUM = r"(\d{1,2}(?:\.\d)?)"
_DASH = r"\s*(?:-|–|—|to)\s*"
EXP_RANGE = re.compile(_NUM + _DASH + _NUM + r"\s*\+?\s*(years?|yrs?|months?)", re.I)
EXP_PLUS = re.compile(r"(?:minimum|min\.?|at\s+least|over)?\s*" + _NUM + r"\s*\+\s*(years?|yrs?)", re.I)
EXP_MIN = re.compile(r"(?:minimum|min\.?|at\s+least)\s+(?:of\s+)?" + _NUM + r"\s*(years?|yrs?)", re.I)
EXP_PLAIN = re.compile(_NUM + r"\s*(years?|yrs?)\s+(?:of\s+)?(?:[\w\-/]+\s+){0,4}experience", re.I)


def strip_html(text: str | None) -> str:
    """Turn HTML (sometimes escaped twice, as Greenhouse sends it) into plain text."""
    if not text:
        return ""
    t = html.unescape(html.unescape(text))
    t = re.sub(r"<(br|/p|/li|/div|/h\d)[^>]*>", "\n", t, flags=re.I)
    t = re.sub(r"<[^>]+>", " ", t)
    t = re.sub(r"[ \t\r\f\v]+", " ", t)
    return re.sub(r"\n\s*\n+", "\n", t).strip()


def _fmt(n: str) -> str:
    return n[:-2] if n.endswith(".0") else n


def extract_experience(text: str) -> str:
    """Pull a short experience requirement such as '1–3 yrs' from a description."""
    if not text:
        return ""
    t = text.replace(" ", " ")
    for m in EXP_RANGE.finditer(t):
        lo, hi, unit = m.group(1), m.group(2), m.group(3).lower()
        try:
            if float(lo) > float(hi) or float(hi) > 30:
                continue
        except ValueError:
            continue
        u = "months" if unit.startswith("month") else "yrs"
        return f"{_fmt(lo)}–{_fmt(hi)} {u}"
    for rx in (EXP_PLUS, EXP_MIN, EXP_PLAIN):
        m = rx.search(t)
        if m:
            n = m.group(1)
            try:
                if float(n) > 30:
                    continue
            except ValueError:
                continue
            return f"{_fmt(n)}+ yrs"
    return ""
