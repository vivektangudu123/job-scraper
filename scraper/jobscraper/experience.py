"""Experience-level filter: keep only SDE-1 / entry-level (1-2 years) roles.

Two layers:
  1. Title rules — cheap, no network. Drop senior titles; accept explicit
     junior titles (SDE-1, Junior, Associate, ...).
  2. Detail check — for ambiguous titles (e.g. plain "Software Engineer"),
     a caller-supplied fetch function returns the job's "Seniority level" and
     description, which we use to confirm or reject.
"""
from __future__ import annotations

import re

from .models import Job

# Matches a years-of-experience requirement, capturing the LEADING number:
#   "5+ years", "3-5 years", "2 to 4 years", "minimum 4 years of experience"
_YEARS_RE = re.compile(
    r"(\d{1,2})\s*(?:\+|\-\s*\d{1,2}|to\s*\d{1,2})?\s*(?:\+)?\s*years?",
    re.IGNORECASE,
)


def min_years_required(text: str) -> int | None:
    """Smallest years-of-experience figure mentioned near 'year(s)'.

    Returns None if no year figure is found. We take the minimum so a posting
    that says both "2 years" and "5 years" is treated leniently (min = 2).
    """
    if not text:
        return None
    nums = [int(m.group(1)) for m in _YEARS_RE.finditer(text) if int(m.group(1)) <= 30]
    return min(nums) if nums else None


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
    # before the junior keywords so "Senior Associate" is treated as senior.
    senior_title = None
    for kw in ef.get("exclude_title_keywords", []):
        if _title_has(title, kw):
            senior_title = f"senior title ('{kw.strip()}')"
            break
    if senior_title is None:
        ty = min_years_required(job.title)
        if ty is not None and ty > max_years:
            senior_title = f"title needs {ty}y"

    # Explicit junior titles (only if not senior) → keep, no fetch needed.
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
    # provided (company APIs); otherwise fetch the detail page (LinkedIn etc.).
    text = job.description or ""
    seniority = (job.seniority or "").strip()
    if not text and fetch_detail:
        detail = fetch_detail(job)
        if detail:
            text = detail.get("text", "") or ""
            seniority = seniority or (detail.get("seniority") or "").strip()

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

    # Couldn't confirm the level.
    if senior_title:
        return False, senior_title
    return bool(ef.get("keep_ambiguous", False)), "unconfirmed"
