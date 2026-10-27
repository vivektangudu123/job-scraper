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
the digest email or the seen-list update.
"""
from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.request

from .config import load_env
from .models import Job

MAX_JOBS_PER_REQUEST = 500
MAX_DESCRIPTION_CHARS = 90_000

_SOURCE_NAMES = {
    "linkedin": "LinkedIn",
    "indeed": "Indeed",
    "naukri": "Naukri",
}


def _posted_at(job: Job) -> str:
    """Return a YYYY-MM-DD date when the source gave one, else an empty string."""
    match = re.match(r"^\s*(\d{4}-\d{2}-\d{2})", job.posted or "")
    return match.group(1) if match else ""


def _payload_job(job: Job) -> dict:
    return {
        "title": job.title,
        "company": job.company or "",
        "location": job.location or "",
        "url": job.url,
        "source": job.source or "",
        "sourceName": _SOURCE_NAMES.get(job.source, job.source.title() if job.source else ""),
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


def push_jobs(
    jobs: list[Job],
    *,
    profile: str = "",
    enabled: bool = True,
    dry_run: bool = False,
) -> bool:
    """Send ``jobs`` to Dossier. Returns True when every batch was accepted.

    Never raises: a failed push is printed and the scrape carries on.
    """
    if not enabled:
        print("Dossier push disabled in the profile (dossier.enabled: false).")
        return False
    if not jobs:
        print("Dossier review queue: no new jobs to send.")
        return True
    if dry_run:
        print(f"[dry-run] Would send {len(jobs)} job(s) to the Dossier review queue.")
        return False

    load_env()
    base_url = os.getenv("DOSSIER_URL", "").strip().rstrip("/")
    token = os.getenv("SCRAPER_TOKEN", "").strip()
    if not base_url or not token:
        print(
            "Dossier review queue: skipped — set DOSSIER_URL and SCRAPER_TOKEN "
            "in the repo-root .env (see .env.example)."
        )
        return False

    endpoint = f"{base_url}/api/scraper/jobs"
    totals = {"received": 0, "added": 0, "skipped": 0, "invalid": 0}
    batches = [
        jobs[index : index + MAX_JOBS_PER_REQUEST]
        for index in range(0, len(jobs), MAX_JOBS_PER_REQUEST)
    ]

    for number, batch in enumerate(batches, start=1):
        payload = {"profile": profile, "jobs": [_payload_job(job) for job in batch]}
        try:
            result = _post(endpoint, token, payload)
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")[:500]
            print(f"! Dossier push failed (HTTP {exc.code}): {detail}")
            return False
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            print(f"! Dossier push failed ({exc}). Is Dossier running at {base_url}?")
            return False
        except (ValueError, TypeError) as exc:
            print(f"! Dossier push got an unreadable response ({exc}).")
            return False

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
    return True
