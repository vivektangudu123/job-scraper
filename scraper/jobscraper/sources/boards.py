"""Remote-job aggregator boards.

Reliable (clean public JSON APIs, and they include a job description so the
experience filter can evaluate them with no extra fetch):
  - RemoteOK   (https://remoteok.com/api)
  - Remotive   (https://remotive.com/api/remote-jobs?search=...)

Best-effort (their public endpoints are auth/bot-gated — RemoteOK-style open
JSON isn't available, so these usually return nothing and the run degrades
gracefully, exactly like the eBay/Qualcomm company adapters):
  - Wellfound (AngelList)  — GraphQL behind Cloudflare / login (HTTP 403)
  - Y Combinator           — Work-at-a-Startup needs a login (HTTP 406)

Each adapter filters to engineering roles that are open to the configured
remote regions (India / Asia / Worldwide / unspecified), then the shared
experience filter trims to entry-level.
"""
from __future__ import annotations

import html
import re
import time

from ..models import Job
from . import http

# Engineering-title gate (same spirit as the Greenhouse one in companies.py).
_ENG_TERMS = (
    "engineer", "developer", "software", "sde", "backend", "frontend",
    "full stack", "fullstack", "python", "c++", "embedded", "programmer", "sdet",
)


def _is_eng(text: str) -> bool:
    low = (text or "").lower()
    return any(t in low for t in _ENG_TERMS)


def _region_ok(location: str, regions: list[str]) -> bool:
    """Keep remote jobs open to one of our regions (or with no stated limit).

    A blank/`anywhere`/`worldwide` location means no geographic restriction, so
    we keep it. Otherwise the candidate-location string must mention one of the
    configured regions (e.g. 'india', 'asia')."""
    low = (location or "").strip().lower()
    if not low:
        return True
    return any(r.lower() in low for r in regions)


def _strip_html(s: str) -> str:
    return re.sub(r"<[^>]+>", " ", html.unescape(s or "")).strip()


# ── RemoteOK ─────────────────────────────────────────────────────────────────
def _remoteok(cfg: dict, bc: dict) -> list[Job]:
    regions = bc.get("remote_regions", [])
    limit = bc.get("max_per_board", 60)
    data = http.get_json("https://remoteok.com/api", delay=cfg.get("request_delay_seconds", 2.0))
    if not isinstance(data, list):
        print("      remoteok: blocked or empty")
        return []
    jobs: list[Job] = []
    for j in data:
        if not isinstance(j, dict) or not j.get("position"):
            continue  # first array element is a legal disclaimer
        title = j.get("position", "")
        tags = " ".join(j.get("tags", []) or [])
        if not (_is_eng(title) or _is_eng(tags)):
            continue
        if not _region_ok(j.get("location", ""), regions):
            continue
        jobs.append(
            Job(
                title=title,
                company=j.get("company", ""),
                location=j.get("location", "") or "Remote",
                url=j.get("url", "") or j.get("apply_url", ""),
                source="remoteok",
                posted=j.get("date", ""),
                matched_query=f"{title} (RemoteOK)",
                description=_strip_html(j.get("description", "")),
            )
        )
        if len(jobs) >= limit:
            break
    return jobs


# ── Remotive ─────────────────────────────────────────────────────────────────
def _remotive(cfg: dict, bc: dict) -> list[Job]:
    regions = bc.get("remote_regions", [])
    per = max(1, bc.get("max_per_board", 60) // max(1, len(bc.get("keywords", []) or [1])))
    delay = cfg.get("request_delay_seconds", 2.0)
    seen: set[str] = set()
    jobs: list[Job] = []
    for kw in bc.get("keywords", []):
        url = f"https://remotive.com/api/remote-jobs?search={kw}&limit={per}"
        data = http.get_json(url, delay=delay)
        if not data:
            continue
        for j in data.get("jobs", []):
            title = j.get("title", "")
            if not _is_eng(title) and not _is_eng(j.get("category", "")):
                continue
            if not _region_ok(j.get("candidate_required_location", ""), regions):
                continue
            link = j.get("url", "")
            if link in seen:
                continue
            seen.add(link)
            jobs.append(
                Job(
                    title=title,
                    company=j.get("company_name", ""),
                    location=j.get("candidate_required_location", "") or "Remote",
                    url=link,
                    source="remotive",
                    posted=j.get("publication_date", ""),
                    matched_query=f"{kw} (Remotive)",
                    description=_strip_html(j.get("description", "")),
                )
            )
        time.sleep(delay)
    return jobs


# ── Wellfound / Y Combinator (best-effort) ───────────────────────────────────
def _wellfound(cfg: dict, bc: dict) -> list[Job]:
    # Wellfound's job data lives behind a Cloudflare-protected GraphQL endpoint
    # that rejects unauthenticated scrapers (HTTP 403). We probe once and bail.
    resp = http.get("https://wellfound.com/role/r/software-engineer", retries=0)
    code = getattr(resp, "status_code", "no response")
    print(f"      wellfound: blocked or login-gated (status {code}) — many of "
          f"these roles also surface via LinkedIn")
    return []


def _yc(cfg: dict, bc: dict) -> list[Job]:
    # YC's Work-at-a-Startup requires a logged-in session (HTTP 406 otherwise);
    # there is no open jobs API. Probe once and bail.
    resp = http.get("https://www.workatastartup.com/companies", retries=0)
    code = getattr(resp, "status_code", "no response")
    print(f"      yc: needs a Work-at-a-Startup login (status {code}) — YC roles "
          f"also surface via LinkedIn and company Greenhouse/Lever boards")
    return []


# ── Orchestration ────────────────────────────────────────────────────────────
_ADAPTERS = {
    "remoteok": ("RemoteOK", _remoteok),
    "remotive": ("Remotive", _remotive),
    "wellfound": ("Wellfound", _wellfound),
    "yc": ("Y Combinator", _yc),
}


def scrape_all(cfg: dict) -> list[Job]:
    bc = cfg.get("boards", {})
    if not bc.get("enabled"):
        return []
    out: list[Job] = []
    for key, (name, fn) in _ADAPTERS.items():
        if not bc.get(key):
            continue
        print(f"  [{name}] ...")
        try:
            found = fn(cfg, bc)
        except Exception as exc:  # never let one board kill the run
            print(f"      ! {name} error: {exc}")
            found = []
        if found:
            print(f"      → {len(found)} eng jobs")
        out += found
    return out
