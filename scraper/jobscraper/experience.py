"""Experience-level filter: keep only SDE-1 / entry-level (1-2 years) roles.

Two layers:
  1. Title rules — cheap, no network. Drop senior titles; accept explicit
     junior titles (SDE-1, Junior, Associate, ...).
  2. Detail check — for ambiguous titles (e.g. plain "Software Engineer"),
     a caller-supplied fetch function returns the job's "Seniority level" and
     description, which we use to confirm or reject (and persist onto the Job
     so downstream consumers like Dossier receive the fetched JD).
"""
from __future__ import annotations

import re

from .models import Job

# Explicit experience-requirement patterns in full job descriptions, avoiding
# false matches on company history ("over the past 2 years"), degrees
# ("4-year degree"), or warranties/contracts.
_EXP_FORWARD_RE = re.compile(
    r"\b(\d{1,2})\s*(?:\+|[-–]\s*\d{1,2}|\s+to\s+\d{1,2})?\s*(?:\+)?\s*"
    r"(?:years?|yrs?\.?)\s+"
    r"(?:of\s+)?"
    r"(?:[a-z+#/. -]{0,35}?\s+)?"
    r"(?:experience|exp\b|background|track\s+record)",
    re.IGNORECASE,
)

_EXP_BACKWARD_RE = re.compile(
    r"\b(?:experience|exp)\s*(?:of|in|:|-|–|required)?\s*"
    r"(?:at\s+least\s+|minimum\s+(?:of\s+)?|min\.?\s+)?"
    r"(\d{1,2})\s*(?:\+|[-–]\s*\d{1,2}|\s+to\s+\d{1,2})?\s*(?:\+)?\s*"
    r"(?:years?|yrs?\.?)",
    re.IGNORECASE,
)

_EXP_MIN_RE = re.compile(
    r"\b(?:minimum|at\s+least|min\.?)\s+(?:of\s+)?(\d{1,2})\s*\+?\s*(?:years?|yrs?\.?)"
    r"(?!\s*(?:degree|diploma|bachelor|old|age|warranty))",
    re.IGNORECASE,
)

# Fallback for short strings (like job titles: "Software Engineer (1-3 years)").
_SHORT_YEARS_RE = re.compile(
    r"\b(\d{1,2})\s*(?:\+|[-–]\s*\d{1,2}|\s+to\s+\d{1,2})?\s*(?:\+)?\s*(?:years?|yrs?\.?)"
    r"(?!\s*(?:degree|diploma|contract|intern|warranty|old))",
    re.IGNORECASE,
)

# Senior titles that contain junior-sounding words ("Associate Director", "AVP")
# or compact/company level tokens ("SDEII", "SMTS", "MTS 2", "Intermediate").
_HARD_SENIOR_TOKENS = (
    "associate director",
    "associate vice president",
    "associate vp",
    "avp",
    "vice president",
    "principal associate",
    "managing associate",
    "senior associate",
    "experienced associate",
    "sdeii",
    "sdeiii",
    "sdeiv",
    "intermediate",
    "smts",
    "pmts",
    "lmts",
    "mts 2",
    "mts-2",
    "mts ii",
    "mts 3",
    "mts-3",
    "mts iii",
    "mts 4",
    "distinguished",
    "fellow",
    "l3",
    "l4",
    "l5",
    "l6",
    "ic3",
    "ic4",
    "ic5",
)

_BOARD_SOURCES = frozenset(
    {"linkedin", "indeed", "naukri", "remoteok", "remotive", "wellfound", "yc"}
)


def min_years_required(text: str) -> int | None:
    """Smallest years-of-experience figure required in `text`.

    Returns None if no experience figure is found. In full descriptions we
    match phrases tied to experience/qualifications so incidental numbers like
    'past 2 years' or '4-year degree' do not mask a '5+ years of experience'
    requirement.
    """
    if not text:
        return None

    nums: list[int] = []
    for rx in (_EXP_FORWARD_RE, _EXP_BACKWARD_RE, _EXP_MIN_RE):
        for m in rx.finditer(text):
            val = int(m.group(1))
            if val <= 30:
                nums.append(val)

    if nums:
        return min(nums)

    # Short strings (e.g. titles like "SDE (1-2 years)") often omit the word
    # "experience"; allow bare year ranges there.
    if len(text.strip()) <= 140:
        short_nums = [
            int(m.group(1))
            for m in _SHORT_YEARS_RE.finditer(text)
            if int(m.group(1)) <= 30
        ]
        return min(short_nums) if short_nums else None

    return None


def _title_has(title_low: str, keyword: str) -> bool:
    """Whole-token match so 'sde i' doesn't match 'sde ii' and 'iii' matches
    'engineer iii,'. Boundaries are 'not alphanumeric' on either side."""
    kw = keyword.strip().lower()
    if not kw:
        return False
    return re.search(rf"(?<![a-z0-9]){re.escape(kw)}(?![a-z0-9])", title_low) is not None


def _has_aws_cert(text: str, cfg: dict) -> bool:
    aw = cfg.get("aws_cert_filter", {})
    if not aw.get("enabled"):
        return False
    low = (text or "").lower()
    return any(kw.lower() in low for kw in aw.get("keywords", []))


def evaluate(job: Job, cfg: dict, fetch_detail=None) -> tuple[bool, str]:
    """Return (keep, reason). Keep if entry-level (1-2y) OR requires AWS cert."""
    ef = cfg.get("experience_filter", {})
    if not ef.get("enabled"):
        return True, "filter off"

    max_years = ef.get("max_years", 2)
    title = job.title.lower()

    # AWS-cert mention in the title → keep regardless of level.
    if _has_aws_cert(job.title, cfg):
        return True, "aws-cert (title)"

    # Is the title clearly senior (by keyword or by stated years)? Checked
    # before the junior keywords so "Senior Associate" / "AVP" is treated as senior.
    senior_title = None
    for kw in (*_HARD_SENIOR_TOKENS, *ef.get("exclude_title_keywords", [])):
        if _title_has(title, kw):
            senior_title = f"senior title ('{kw.strip()}')"
            break
    if senior_title is None:
        ty = min_years_required(job.title)
        if ty is not None and ty > max_years:
            senior_title = f"title needs {ty}y"

    # Explicit junior titles (only if not senior) → keep.
    # Note: if Dossier push is enabled and the job lacks a description, we still
    # skip unnecessary LinkedIn fetches unless needed, as Dossier can fetch or
    # use what's available; for ambiguous titles we always save fetched JDs.
    if senior_title is None:
        for kw in ef.get("include_title_keywords", []):
            if _title_has(title, kw):
                return True, f"junior title ('{kw.strip()}')"

    # A senior-titled job can only be rescued by an AWS-cert requirement. To
    # avoid a wasted detail fetch on every "Senior X" role, only bother fetching
    # one if its title hints at cloud/AWS work. Otherwise drop it immediately.
    aw = cfg.get("aws_cert_filter", {})
    cloud_hints = [h.lower() for h in aw.get("title_hints", [])]
    if senior_title and not job.description:
        if not (aw.get("enabled") and any(h in title for h in cloud_hints)):
            return False, f"{senior_title} (no cloud hint)"

    # Gather the job description + seniority. Prefer what the source already
    # provided (company APIs); otherwise fetch the detail page (LinkedIn etc.)
    # and persist it onto `job` so Dossier gets the full text too.
    text = job.description or ""
    seniority = (job.seniority or "").strip()
    if not text and fetch_detail and ef.get("fetch_seniority", True):
        detail = fetch_detail(job)
        if detail:
            text = detail.get("text", "") or ""
            seniority = seniority or (detail.get("seniority") or "").strip()
            if text:
                job.description = text
            if seniority and not job.seniority:
                job.seniority = seniority

    if text or seniority:
        # AWS-cert requirement overrides everything (kept regardless of level).
        if _has_aws_cert(text, cfg):
            return True, "aws-cert (description)"

        # A senior title can now only survive via AWS cert (handled above).
        if senior_title:
            return False, f"{senior_title}, no aws-cert"

        if seniority in ef.get("allowed_seniority", []):
            return True, f"seniority={seniority}"
        if seniority in ef.get("reject_seniority", []):
            return False, f"seniority={seniority}"

        # Seniority unknown/"Not Applicable" → use years in the description.
        yrs = min_years_required(text)
        if yrs is not None:
            return (yrs <= max_years), f"desc needs {yrs}y"

    # Couldn't confirm the level from explicit years.
    if senior_title:
        return False, senior_title
    # Curated company portals (Greenhouse, Lever, Amazon, TI, Workday) often write
    # skill-based rubrics on entry/L1-L2 roles without stating "X years". Allow
    # keeping those non-senior roles while keeping open job boards strict.
    is_company_portal = bool(job.source) and job.source.lower() not in _BOARD_SOURCES
    if is_company_portal and ef.get("keep_ambiguous_companies", False):
        return True, "company role (no yrs stated)"
    return bool(ef.get("keep_ambiguous", False)), "unconfirmed"
