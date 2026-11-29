"""LinkedIn scraper using the public 'jobs-guest' endpoint (no login required).

This is the most reliable free source. The endpoint returns an HTML fragment of
job cards that we parse with BeautifulSoup.
"""
from __future__ import annotations

import re
import time

from bs4 import BeautifulSoup

from ..models import Job
from . import http

GUEST_URL = "https://www.linkedin.com/jobs-guest/jobs/api/seeMoreJobPostings/search"
DETAIL_URL = "https://www.linkedin.com/jobs-guest/jobs/api/jobPosting/{job_id}"


def _job_id(url: str) -> str | None:
    """Extract the numeric posting id from a LinkedIn job URL."""
    m = re.search(r"(\d{6,})", url.split("?")[0])
    return m.group(1) if m else None


def fetch_detail(url: str, cfg: dict) -> dict | None:
    """Fetch a job's detail page; return its seniority level and description text.

    Used by the experience filter to resolve ambiguous titles. Returns None if
    the id can't be parsed or the request is blocked.
    """
    job_id = _job_id(url)
    if not job_id:
        return None
    delay = cfg.get("experience_filter", {}).get("detail_delay_seconds", 1.0)
    resp = http.get(DETAIL_URL.format(job_id=job_id), delay=delay)
    if resp is None or resp.status_code != 200:
        return None

    soup = BeautifulSoup(resp.text, "html.parser")
    seniority = ""
    for li in soup.select(".description__job-criteria-item"):
        head = li.select_one(".description__job-criteria-subheader")
        val = li.select_one(".description__job-criteria-text")
        if head and val and "seniority" in head.get_text(strip=True).lower():
            seniority = val.get_text(strip=True)
            break

    desc_el = soup.select_one(".show-more-less-html__markup") or soup.select_one(
        ".description__text"
    )
    text = desc_el.get_text(" ", strip=True) if desc_el else ""
    time.sleep(delay)
    return {"seniority": seniority, "text": text}


def _tpr_param(hours: int) -> str:
    """LinkedIn time-posted-range filter, e.g. r86400 = last 24h."""
    return f"r{max(1, int(hours)) * 3600}"


def scrape(keyword: str, location: str, cfg: dict) -> list[Job]:
    jobs: list[Job] = []
    delay = cfg.get("request_delay_seconds", 2.0)
    max_pages = cfg.get("max_pages", 3)
    tpr = _tpr_param(cfg.get("posted_within_hours", 24))

    for page in range(max_pages):
        params = {
            "keywords": keyword,
            "location": location,
            "f_TPR": tpr,
            "start": page * 10,
        }
        resp = http.get(GUEST_URL, params=params, delay=delay)
        if resp is None or resp.status_code != 200:
            code = getattr(resp, "status_code", "no response")
            if page == 0:
                print(f"      linkedin: blocked or empty (status {code})")
            break

        cards = BeautifulSoup(resp.text, "html.parser").find_all("li")
        if not cards:
            time.sleep(delay)
            break

        for li in cards:
            job = _parse_card(li, keyword, location)
            if job:
                jobs.append(job)

        time.sleep(delay)

    return jobs


def _parse_card(li, keyword: str, location: str) -> Job | None:
    title_el = li.select_one(".base-search-card__title")
    company_el = li.select_one(".base-search-card__subtitle")
    loc_el = li.select_one(".job-search-card__location")
    link_el = li.select_one("a.base-card__full-link") or li.select_one("a[href]")
    time_el = li.select_one("time")

    if not title_el or not link_el:
        return None

    url = link_el.get("href", "").strip()
    if not url:
        return None

    return Job(
        title=title_el.get_text(strip=True),
        company=company_el.get_text(strip=True) if company_el else "",
        location=loc_el.get_text(strip=True) if loc_el else location,
        url=url,
        source="linkedin",
        posted=(time_el.get("datetime", "").strip() if time_el else ""),
        matched_query=f"{keyword} @ {location}",
    )
