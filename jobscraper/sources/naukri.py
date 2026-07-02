"""Naukri.com scraper (best-effort) via its public JSON search API.

Naukri serves results through an internal JSON API that requires a couple of
app-identifying headers. These can change and the API may rate-limit, so this
is best-effort and degrades gracefully.
"""
from __future__ import annotations

import time

from ..models import Job
from . import http

API = "https://www.naukri.com/jobapi/v3/search"


def scrape(keyword: str, location: str, cfg: dict) -> list[Job]:
    jobs: list[Job] = []
    delay = cfg.get("request_delay_seconds", 2.0)
    max_pages = cfg.get("max_pages", 3)
    city = location.split(",")[0].strip()

    headers = {
        "appid": "109",
        "systemid": "Naukri",
        "Accept": "application/json",
        "Referer": "https://www.naukri.com/",
    }

    for page in range(1, max_pages + 1):
        params = {
            "noOfResults": 20,
            "urlType": "search_by_key_loc",
            "searchType": "adv",
            "keyword": keyword,
            "location": city,
            "pageNo": page,
            "k": keyword,
            "l": city,
            "seoKey": f"{keyword}-jobs-in-{city}".lower().replace(" ", "-"),
        }
        resp = http.get(API, params=params, headers=headers, delay=delay)
        if resp is None or resp.status_code != 200:
            if page == 1:
                code = getattr(resp, "status_code", "no response")
                print(f"      naukri: blocked or empty (status {code})")
            break

        try:
            data = resp.json()
        except ValueError:
            if page == 1:
                print("      naukri: non-JSON response (likely bot-blocked)")
            break

        details = data.get("jobDetails") or []
        if not details:
            break

        for item in details:
            job = _parse_item(item, keyword, location)
            if job:
                jobs.append(job)

        time.sleep(delay)

    return jobs


def _parse_item(item: dict, keyword: str, location: str) -> Job | None:
    title = item.get("title") or ""
    if not title:
        return None
    jdurl = item.get("jdURL") or ""
    if jdurl.startswith("/"):
        jdurl = "https://www.naukri.com" + jdurl

    # Salary / location often live in the placeholders list.
    loc = ""
    for ph in item.get("placeholders") or []:
        if ph.get("type") == "location":
            loc = ph.get("label", "")
            break

    return Job(
        title=title,
        company=item.get("companyName", ""),
        location=loc or location.split(",")[0].strip(),
        url=jdurl,
        source="naukri",
        posted=item.get("footerPlaceholderLabel", ""),
        matched_query=f"{keyword} @ {location}",
    )
