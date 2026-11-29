"""Shared data model for a scraped job posting."""
from __future__ import annotations

import hashlib
import re
from dataclasses import asdict, dataclass
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

SOURCE_LABELS: dict[str, str] = {
    "linkedin": "LinkedIn",
    "indeed": "Indeed",
    "naukri": "Naukri",
    "nvidia": "NVIDIA",
    "target": "Target",
    "intel": "Intel",
    "adobe": "Adobe",
    "amazon": "Amazon",
    "microsoft": "Microsoft",
    "ti": "Texas Instruments",
    "greenhouse": "Greenhouse",
    "lever": "Lever",
    "ebay": "eBay",
    "qualcomm": "Qualcomm",
    "remoteok": "RemoteOK",
    "remotive": "Remotive",
    "wellfound": "Wellfound",
    "yc": "Y Combinator",
}

_LINKEDIN_JOB_RE = re.compile(
    r"^https?://(?:[a-z]{2,3}\.)?linkedin\.com/jobs/view/(?:[^/?#]*?-)?(\d{6,})(?:[/?#]|$)",
    re.IGNORECASE,
)

# Query parameters that uniquely identify a posting (e.g. Greenhouse ?gh_jid=,
# Indeed ?jk=, career portals ?jobId= / ?reqId=) and MUST NOT be stripped.
_IDENTITY_QUERY_KEYS = frozenset(
    {
        "gh_jid",
        "jk",
        "jobid",
        "job_id",
        "jid",
        "reqid",
        "req_id",
        "requisitionid",
        "postingid",
        "id",
    }
)


def source_label(source: str) -> str:
    """Human-friendly display name for a source key."""
    key = (source or "").strip().lower()
    if not key:
        return "Other"
    return SOURCE_LABELS.get(key, source.title())


def _norm(text: str) -> str:
    """Lowercase, collapse whitespace — used for dedupe keys."""
    return re.sub(r"\s+", " ", (text or "").strip().lower())


def _strip_tracking_params(url: str) -> str:
    """Strip tracking query params while preserving job-identifying params like `gh_jid` and `jk`."""
    raw = (url or "").strip()
    if not raw:
        return ""
    try:
        parts = urlsplit(raw)
    except ValueError:
        return raw.split("?")[0].rstrip("/")

    kept = [
        (k, v)
        for k, v in parse_qsl(parts.query, keep_blank_values=False)
        if k.lower() in _IDENTITY_QUERY_KEYS and v.strip()
    ]
    kept.sort(key=lambda kv: kv[0].lower())
    clean_path = parts.path.rstrip("/")
    clean_query = urlencode(kept)
    return urlunsplit((parts.scheme, parts.netloc, clean_path, clean_query, ""))


@dataclass
class Job:
    title: str
    company: str
    location: str
    url: str
    source: str  # e.g. "linkedin" | "amazon" | "ti" | "greenhouse" | "remoteok"
    posted: str = ""  # ISO date or human string if available
    # keyword/location that surfaced this job (for the digest)
    matched_query: str = ""
    salary: str = ""
    exp_reason: str = ""  # why the experience filter kept this job
    description: str = ""  # full JD text when the source provides it
    seniority: str = ""  # seniority level when the source provides it
    detail_url: str = ""  # API URL to fetch the JD if not already populated

    def raw_clean_url(self) -> str:
        """Strip tracking params (preserving job ID params like ?gh_jid=) without host rewriting."""
        return _strip_tracking_params(self.url)

    def clean_url(self) -> str:
        """Strip tracking query params and canonicalize LinkedIn URLs by job ID."""
        raw = self.raw_clean_url()
        m = _LINKEDIN_JOB_RE.match(raw)
        if m:
            return f"https://www.linkedin.com/jobs/view/{m.group(1)}"
        return raw

    def _fallback_basis(self) -> str:
        return f"{_norm(self.company)}|{_norm(self.title)}|{_norm(self.location)}"

    def dedupe_key(self) -> str:
        """Stable id: prefer the canonicalized URL, else company+title+location hash."""
        base = self.clean_url() or self._fallback_basis()
        return hashlib.sha1(base.encode("utf-8")).hexdigest()[:16]

    def legacy_dedupe_key(self) -> str:
        """Pre-canonicalization key so historical LinkedIn path URLs in seen_jobs.json still match."""
        base = self.raw_clean_url() or self._fallback_basis()
        return hashlib.sha1(base.encode("utf-8")).hexdigest()[:16]

    def tracker_match_key(self) -> str:
        """Key used to detect a job already present in the job-tracker."""
        url = self.clean_url()
        if url:
            return url
        return f"{_norm(self.company)}|{_norm(self.title)}"

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> Job:
        allowed = {f for f in cls.__dataclass_fields__}
        return cls(**{k: v for k, v in data.items() if k in allowed})
