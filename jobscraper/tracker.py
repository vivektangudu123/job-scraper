"""Write newly discovered jobs into the Frictionless job-tracker's data.json.

Schema mirrors apps/job-tracker/app.lua: a top-level object with "applications"
(and "resumes") arrays. New jobs are added as status "bookmarked" so they appear
in the /ui dashboard's list, ready for you to review and apply.
"""
from __future__ import annotations

import datetime as _dt
import json
import shutil

from .config import TRACKER_DATA_FILE
from .models import Job


def _today() -> str:
    return _dt.date.today().isoformat()


def _load() -> dict:
    if TRACKER_DATA_FILE.exists():
        try:
            with open(TRACKER_DATA_FILE, "r", encoding="utf-8") as fh:
                data = json.load(fh)
        except (ValueError, OSError):
            data = {}
    else:
        data = {}
    data.setdefault("applications", [])
    data.setdefault("resumes", [])
    return data


def _next_id(apps: list[dict]) -> int:
    max_id = 0
    for app in apps:
        if isinstance(app.get("id"), int) and app["id"] > max_id:
            max_id = app["id"]
    return max_id + 1


def _existing_keys(apps: list[dict]) -> set[str]:
    keys = set()
    for app in apps:
        url = (app.get("url") or "").split("?")[0].rstrip("/")
        if url:
            keys.add(url)
        keys.add(f"{(app.get('company') or '').strip().lower()}|"
                 f"{(app.get('position') or '').strip().lower()}")
    return keys


def add_jobs(jobs: list[Job]) -> int:
    """Append jobs not already present. Returns count actually added."""
    if not jobs:
        return 0
    if not TRACKER_DATA_FILE.parent.exists():
        TRACKER_DATA_FILE.parent.mkdir(parents=True, exist_ok=True)

    data = _load()
    apps = data["applications"]
    existing = _existing_keys(apps)

    # Back up before mutating, in case anything goes wrong.
    if TRACKER_DATA_FILE.exists():
        shutil.copy2(TRACKER_DATA_FILE, TRACKER_DATA_FILE.with_suffix(".json.bak"))

    added = 0
    next_id = _next_id(apps)
    for job in jobs:
        key_url = job.clean_url()
        key_cp = f"{job.company.strip().lower()}|{job.title.strip().lower()}"
        if (key_url and key_url in existing) or key_cp in existing:
            continue

        apps.append(
            {
                "id": next_id,
                "company": job.company,
                "position": job.title,
                "url": job.url,
                "status": "bookmarked",
                "dateAdded": _today(),
                "dateApplied": "",
                "location": job.location,
                "hqAddress": "",
                "website": "",
                "salaryMin": 0,
                "salaryMax": 0,
                "notes": f"Found by scraper on {_today()} via {job.source} "
                         f"(search: {job.matched_query})."
                         + (f" Experience match: {job.exp_reason}." if job.exp_reason else ""),
                "resumeId": None,
                "timeline": [
                    {
                        "date": _today(),
                        "event": "added",
                        "note": f"Auto-added from {job.source}",
                        "fromStatus": "",
                        "toStatus": "bookmarked",
                    }
                ],
            }
        )
        existing.add(key_url or key_cp)
        next_id += 1
        added += 1

    if added:
        with open(TRACKER_DATA_FILE, "w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=2, ensure_ascii=False)

    return added
