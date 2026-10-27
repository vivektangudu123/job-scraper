"""Indeed scraper (best-effort).

Indeed (indeed.com / in.indeed.com) sits behind Cloudflare and aggressively
blocks automated requests, so this often returns nothing. We try anyway and
degrade gracefully — LinkedIn remains the reliable backbone.
"""
from __future__ import annotations

import time

from bs4 import BeautifulSoup

from ..models import Job
from . import http

BASE = "https://in.indeed.com/jobs"


def _fromage(hours: int) -> int:
    return max(1, round(hours / 24))  # Indeed filters by days ("fromage")


def scrape(keyword: str, location: str, cfg: dict) -> list[Job]:
    jobs: list[Job] = []
    delay = cfg.get("request_delay_seconds", 2.0)
    max_pages = cfg.get("max_pages", 3)
    # Indeed wants a plain city name, not the full "City, State, Country" string.
    city = location.split(",")[0].strip()

    for page in range(max_pages):
        params = {
            "q": keyword,
            "l": city,
            "fromage": _fromage(cfg.get("posted_within_hours", 24)),
            "start": page * 10,
        }
        resp = http.get(BASE, params=params, delay=delay)
        if resp is None or resp.status_code != 200:
            if page == 0:
                code = getattr(resp, "status_code", "no response")
                print(f"      indeed: blocked or empty (status {code})")
            break

        soup = BeautifulSoup(resp.text, "html.parser")
        cards = soup.select("div.job_seen_beacon") or soup.select("a.tapItem")
        if not cards:
            if page == 0:
                print("      indeed: no parseable cards (likely bot-blocked)")
            break

        for card in cards:
            job = _parse_card(card, keyword, location, city)
            if job:
                jobs.append(job)

        time.sleep(delay)

    return jobs


def _parse_card(card, keyword, location, city) -> Job | None:
    title_el = card.select_one("h2.jobTitle span") or card.select_one("h2.jobTitle")
    company_el = card.select_one("[data-testid='company-name']") or card.select_one(
        "span.companyName"
    )
    loc_el = card.select_one("[data-testid='text-location']") or card.select_one(
        "div.companyLocation"
    )
    link_el = card.select_one("a.jcs-JobTitle") or card.select_one("h2.jobTitle a")

    if not title_el:
        return None

    href = ""
    if link_el and link_el.get("href"):
        href = link_el["href"]
        if href.startswith("/"):
            href = "https://in.indeed.com" + href

    return Job(
        title=title_el.get_text(strip=True),
        company=company_el.get_text(strip=True) if company_el else "",
        location=loc_el.get_text(strip=True) if loc_el else city,
        url=href,
        source="indeed",
        matched_query=f"{keyword} @ {location}",
    )
