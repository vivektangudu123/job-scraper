"""Push newly found jobs into Dossier's human review queue.

The scraper never applies to anything. It posts the postings it found to
Dossier's ``POST /api/scraper/jobs`` endpoint, where they wait on the Review
page until a person approves one. Approving a posting is what starts the AI
draft; the draft needs a second approval before it becomes an application.

Configuration (environment, normally in the repo-root ``.env``)::

    DOSSIER_URL=http://localhost:3000
    SCRAPER_TOKEN=<the same value Dossier has>

A profile can turn the push off with::

    dossier:
      enabled: false

Failures are reported and swallowed: a Dossier that is asleep must not stop
the digest email, and failed batches are buffered by runner.py for retry on
the next run.
"""
from __future__ import annotations

import datetime as _dt
import json
import os
import re
import urllib.error
import urllib.request
from typing import Literal

from .config import load_env
from .models import Job, source_label

MAX_JOBS_PER_REQUEST = 500
MAX_DESCRIPTION_CHARS = 90_000

PushOutcome = Literal["ok", "skipped", "failed"]

_REL_DAYS_RE = re.compile(r"posted\s+(\d{1,2})\s+days?\s+ago", re.IGNORECASE)
_EPOCH_RE = re.compile(r"^\d{10,13}$")
_DATE_FORMATS = (
    "%B %d, %Y",   # Amazon: "October 27, 2026"
    "%b %d, %Y",   # "Oct 27, 2026"
    "%d %b %Y",    # "27 Oct 2026"
    "%d %B %Y",    # "27 October 2026"
    "%Y/%m/%d",    # Oracle ORC: "2026/10/27"
)


def _posted_at(job: Job, today: _dt.date | None = None) -> str:
    """Normalize source-specific posted strings to YYYY-MM-DD when possible."""
    raw = (job.posted or "").strip()
    if not raw:
        return ""

    # 1. ISO date / timestamp: "2026-10-27" or "2026-10-27T14:20:00Z"
    match = re.match(r"^(\d{4})-(\d{2})-(\d{2})", raw)
    if match:
        try:
            return _dt.date(int(match.group(1)), int(match.group(2)), int(match.group(3))).isoformat()
        except ValueError:
            return ""

    # 2. Unix timestamp in seconds or milliseconds (e.g. Lever `createdAt`)
    if _EPOCH_RE.match(raw):
        ts = int(raw)
        if ts > 10_000_000_000:
            ts = ts // 1000
        try:
            return _dt.datetime.fromtimestamp(ts, tz=_dt.timezone.utc).date().isoformat()
        except (OverflowError, OSError, ValueError):
            return ""

    # 3. Workday relative strings ("Posted Today", "Posted Yesterday", "Posted 3 Days Ago")
    ref = today or _dt.date.today()
    low = raw.lower()
    if "today" in low or "just posted" in low:
        return ref.isoformat()
    if "yesterday" in low:
        return (ref - _dt.timedelta(days=1)).isoformat()
    rel = _REL_DAYS_RE.search(low)
    if rel and "+" not in raw:
        return (ref - _dt.timedelta(days=int(rel.group(1)))).isoformat()

    # 4. Named-month / slash dates (Amazon, Oracle ORC)
    for fmt in _DATE_FORMATS:
        try:
            return _dt.datetime.strptime(raw, fmt).date().isoformat()
        except ValueError:
            continue

    return ""


def _payload_job(job: Job) -> dict:
    return {
        "title": job.title,
        "company": job.company or "",
        "location": job.location or "",
        "url": job.clean_url() or job.url,
        "source": job.source or "",
        "sourceName": source_label(job.source),
        "externalId": job.dedupe_key(),
        "postedAt": _posted_at(job),
        "salary": (job.salary or "")[:200],
        "description": (job.description or "")[:MAX_DESCRIPTION_CHARS],
        "matchedQuery": job.matched_query or "",
        "experienceReason": (job.exp_reason or "")[:1000],
    }


def _post(url: str, token: str, payload: dict) -> dict:
    request = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "authorization": f"Bearer {token}",
            "content-type": "application/json",
            "accept": "application/json",
            "user-agent": "jobscraper/dossier-push",
        },
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=120) as response:
        body = response.read().decode("utf-8", errors="replace")
    return json.loads(body) if body else {}


def configured_dossier_url() -> str | None:
    """Return DOSSIER_URL if both DOSSIER_URL and SCRAPER_TOKEN are set."""
    load_env()
    base_url = os.getenv("DOSSIER_URL", "").strip().rstrip("/")
    token = os.getenv("SCRAPER_TOKEN", "").strip()
    return base_url if (base_url and token) else None


def push_jobs_detailed(
    jobs: list[Job],
    *,
    profile: str = "",
    enabled: bool = True,
    dry_run: bool = False,
) -> tuple[PushOutcome, list[Job]]:
    """Send ``jobs`` to Dossier and return ``(outcome, unsent_jobs)``.

    - ``"ok"``: all batches accepted (or ``jobs`` was empty).
    - ``"skipped"``: push disabled, dry-run, or Dossier env vars not configured.
    - ``"failed"``: Dossier was configured, but a network/HTTP error stopped
      delivery; ``unsent_jobs`` holds the unaccepted batch(es) for retry.
    """
    if not enabled:
        print("Dossier push disabled in the profile (dossier.enabled: false).")
        return "skipped", []
    if not jobs:
        print("Dossier review queue: no new jobs to send.")
        return "ok", []
    if dry_run:
        print(f"[dry-run] Would send {len(jobs)} job(s) to the Dossier review queue.")
        return "skipped", []

    load_env()
    base_url = os.getenv("DOSSIER_URL", "").strip().rstrip("/")
    token = os.getenv("SCRAPER_TOKEN", "").strip()
    if not base_url or not token:
        print(
            "Dossier review queue: skipped — set DOSSIER_URL and SCRAPER_TOKEN "
            "in the repo-root .env (see .env.example)."
        )
        return "skipped", []

    endpoint = f"{base_url}/api/scraper/jobs"
    totals = {"received": 0, "added": 0, "skipped": 0, "invalid": 0}
    batches = [
        jobs[index : index + MAX_JOBS_PER_REQUEST]
        for index in range(0, len(jobs), MAX_JOBS_PER_REQUEST)
    ]

    for index, batch in enumerate(batches):
        number = index + 1
        payload = {"profile": profile, "jobs": [_payload_job(job) for job in batch]}
        try:
            result = _post(endpoint, token, payload)
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")[:500]
            print(f"! Dossier push failed (HTTP {exc.code}): {detail}")
            remaining = [j for b in batches[index:] for j in b]
            return "failed", remaining
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            print(f"! Dossier push failed ({exc}). Is Dossier running at {base_url}?")
            remaining = [j for b in batches[index:] for j in b]
            return "failed", remaining
        except (ValueError, TypeError) as exc:
            print(f"! Dossier push got an unreadable response ({exc}).")
            remaining = [j for b in batches[index:] for j in b]
            return "failed", remaining

        for key in totals:
            totals[key] += int(result.get(key, 0) or 0)
        suffix = f" (batch {number}/{len(batches)})" if len(batches) > 1 else ""
        print(
            f"Dossier review queue: sent {len(batch)}{suffix}; "
            f"added {result.get('added', 0)}, skipped {result.get('skipped', 0)}, "
            f"invalid {result.get('invalid', 0)}."
        )

    print(
        f"Dossier review queue total: {totals['added']} new posting(s) waiting "
        f"for review at {base_url}/review."
    )
    return "ok", []


def push_jobs(
    jobs: list[Job],
    *,
    profile: str = "",
    enabled: bool = True,
    dry_run: bool = False,
) -> bool:
    """Backwards-compatible bool wrapper around ``push_jobs_detailed``."""
    outcome, _ = push_jobs_detailed(
        jobs, profile=profile, enabled=enabled, dry_run=dry_run
    )
    return outcome == "ok"
