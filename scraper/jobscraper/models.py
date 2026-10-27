"""Shared data model for a scraped job posting."""
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field


def _norm(text: str) -> str:
    """Lowercase, collapse whitespace — used for dedupe keys."""
    return re.sub(r"\s+", " ", (text or "").strip().lower())


@dataclass
class Job:
    title: str
    company: str
    location: str
    url: str
    source: str  # "linkedin" | "indeed" | "naukri"
    posted: str = ""  # ISO date or human string if available
    # keyword/location that surfaced this job (for the digest)
    matched_query: str = ""
    salary: str = ""
    exp_reason: str = ""  # why the experience filter kept this job
    description: str = ""  # full JD text when the source provides it
    seniority: str = ""  # seniority level when the source provides it
    detail_url: str = ""  # API URL to fetch the JD if not already populated

    def clean_url(self) -> str:
        """Strip tracking query params for a stable identity."""
        return (self.url or "").split("?")[0].rstrip("/")

    def dedupe_key(self) -> str:
        """Stable id: prefer the cleaned URL, else company+title hash."""
        base = self.clean_url()
        if not base:
            base = f"{_norm(self.company)}|{_norm(self.title)}|{_norm(self.location)}"
        return hashlib.sha1(base.encode("utf-8")).hexdigest()[:16]

    def tracker_match_key(self) -> str:
        """Key used to detect a job already present in the job-tracker."""
        url = self.clean_url()
        if url:
            return url
        return f"{_norm(self.company)}|{_norm(self.title)}"
