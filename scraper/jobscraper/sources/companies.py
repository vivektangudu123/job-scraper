"""Scrape jobs directly from company career sites.

Confirmed-working adapters:
  - NVIDIA  (Workday CXS API)
  - Target  (Workday CXS API)
  - Microsoft (gcsservices careers API)

Best-effort (their public APIs are locked/erratic, so they may return nothing):
  - Qualcomm (Eightfold — public API often returns 403)
  - eBay     (Phenom — /api/jobs is finicky)

Each adapter yields Job objects. Where the platform gives us a job description
(or we can fetch one cheaply), we populate Job.description / Job.detail_url so the
experience + AWS-cert filter can evaluate company jobs the same way it does
LinkedIn ones.
"""
from __future__ import annotations

import html
import json
import re
import time

from ..models import Job
from . import http

# ── Workday (NVIDIA, Target, and any other Workday tenant) ───────────────────
# tenant config: (api_host, tenant, site, careers_base_for_apply_links)
WORKDAY = {
    "nvidia": {
        "name": "NVIDIA",
        "host": "https://nvidia.wd5.myworkdayjobs.com",
        "tenant": "nvidia",
        "site": "NVIDIAExternalCareerSite",
    },
    "target": {
        "name": "Target",
        "host": "https://target.wd5.myworkdayjobs.com",
        "tenant": "target",
        "site": "targetcareers",
    },
    "intel": {
        "name": "Intel",
        "host": "https://intel.wd1.myworkdayjobs.com",
        "tenant": "intel",
        "site": "External",
    },
    "adobe": {
        "name": "Adobe",
        "host": "https://adobe.wd5.myworkdayjobs.com",
        "tenant": "adobe",
        "site": "external_experienced",
    },
}


def _workday_search(
    conf: dict, keyword: str, cfg: dict, limit: int, location: str = ""
) -> list[Job]:
    """Query a Workday CXS /jobs endpoint and return Job objects.

    Workday's searchText also matches location, so we append the country/city
    (e.g. "software engineer India") to scope results — this is more reliable
    across tenants than guessing per-tenant location facet GUIDs.
    """
    url = f"{conf['host']}/wday/cxs/{conf['tenant']}/{conf['site']}/jobs"
    delay = cfg.get("request_delay_seconds", 2.0)
    search_text = f"{keyword} {location}".strip()
    jobs: list[Job] = []
    offset = 0
    page_size = 20

    while offset < limit:
        body = {
            "appliedFacets": {},
            "limit": page_size,
            "offset": offset,
            "searchText": search_text,
        }
        resp = http.get_json_post(
            url,
            body,
            headers={"Origin": conf["host"], "Referer": f"{conf['host']}/{conf['site']}"},
            delay=delay,
        )
        if not resp:
            break
        postings = resp.get("jobPostings") or []
        if not postings:
            break
        for p in postings:
            ext = p.get("externalPath", "")
            view_url = f"{conf['host']}/{conf['site']}{ext}" if ext else conf["host"]
            detail_url = (
                f"{conf['host']}/wday/cxs/{conf['tenant']}/{conf['site']}{ext}"
                if ext
                else ""
            )
            jobs.append(
                Job(
                    title=p.get("title", ""),
                    company=conf["name"],
                    location=p.get("locationsText", ""),
                    url=view_url,
                    source=conf["name"].lower(),
                    posted=p.get("postedOn", ""),
                    matched_query=f"{keyword} @ {conf['name']}",
                    detail_url=detail_url,
                )
            )
        offset += page_size
        time.sleep(delay)
    return jobs


def fetch_workday_detail(job: Job, cfg: dict) -> dict | None:
    """Fetch a Workday job's description for the experience filter."""
    if not job.detail_url:
        return None
    resp = http.get_json(job.detail_url, delay=cfg.get("request_delay_seconds", 2.0))
    if not resp:
        return None
    info = resp.get("jobPostingInfo") or {}
    return {"seniority": "", "text": info.get("jobDescription", "") or ""}


# ── Microsoft (gcsservices careers API) ──────────────────────────────────────
def _microsoft_search(keyword: str, location: str, cfg: dict, limit: int) -> list[Job]:
    base = "https://gcsservices.careers.microsoft.com/search/api/v1/search"
    delay = cfg.get("request_delay_seconds", 2.0)
    jobs: list[Job] = []
    page = 1
    page_size = 20

    while len(jobs) < limit:
        params = {
            "q": keyword,
            "lc": location,
            "l": "en_us",
            "pg": page,
            "pgSz": page_size,
            "o": "Relevance",
            "flt": "true",
        }
        resp = http.get(
            base,
            params=params,
            delay=delay,
            headers={"Accept": "application/json"},
        )
        if resp is None or resp.status_code != 200:
            if page == 1:
                code = getattr(resp, "status_code", "no response")
                print(f"      microsoft: blocked or empty (status {code})")
            break
        try:
            data = resp.json()
        except ValueError:
            break
        result = (data.get("operationResult") or {}).get("result") or {}
        items = result.get("jobs") or []
        if not items:
            break
        for it in items:
            job_id = it.get("jobId", "")
            props = it.get("properties") or {}
            loc = props.get("locations") or props.get("primaryLocation") or location
            if isinstance(loc, list):
                loc = ", ".join(loc[:2])
            jobs.append(
                Job(
                    title=it.get("title", ""),
                    company="Microsoft",
                    location=loc or location,
                    url=f"https://jobs.careers.microsoft.com/global/en/job/{job_id}",
                    source="microsoft",
                    posted=props.get("postingDate", ""),
                    matched_query=f"{keyword} @ Microsoft ({location})",
                    description=props.get("description", "") or "",
                )
            )
        page += 1
        time.sleep(delay)
    return jobs


# ── Amazon (public amazon.jobs search API) ───────────────────────────────────
def _amazon_search(keyword: str, cfg: dict, limit: int) -> list[Job]:
    base = "https://www.amazon.jobs/en/search.json"
    delay = cfg.get("request_delay_seconds", 2.0)
    jobs: list[Job] = []
    offset = 0
    page = 10

    while len(jobs) < limit:
        params = {
            "base_query": keyword,
            "country": "IND",  # restrict to India
            "result_limit": page,
            "offset": offset,
            "sort": "recent",
        }
        resp = http.get(base, params=params, delay=delay, headers={"Accept": "application/json"})
        if resp is None or resp.status_code != 200:
            if offset == 0:
                code = getattr(resp, "status_code", "no response")
                print(f"      amazon: blocked or empty (status {code})")
            break
        try:
            data = resp.json()
        except ValueError:
            break
        items = data.get("jobs") or []
        if not items:
            break
        for it in items:
            path = it.get("job_path", "")
            url = f"https://www.amazon.jobs{path}" if path else ""
            # Combine the bits that mention experience for the filter.
            desc = " ".join(
                filter(
                    None,
                    [
                        it.get("description_short", ""),
                        it.get("basic_qualifications", ""),
                        it.get("preferred_qualifications", ""),
                    ],
                )
            )
            jobs.append(
                Job(
                    title=it.get("title", ""),
                    company="Amazon",
                    location=it.get("location", ""),
                    url=url,
                    source="amazon",
                    posted=it.get("posted_date", ""),
                    matched_query=f"{keyword} @ Amazon",
                    description=desc,
                )
            )
        offset += page
        time.sleep(delay)
    return jobs


# ── eBay (Phenom — best effort) ──────────────────────────────────────────────
def _ebay_search(keyword: str, cfg: dict, limit: int) -> list[Job]:
    url = "https://jobs.ebayinc.com/api/jobs"
    delay = cfg.get("request_delay_seconds", 2.0)
    params = {
        "keyword": keyword,
        "sortBy": "relevance",
        "page": 1,
        "limit": min(limit, 20),
        "cultureId": "us-en",
    }
    resp = http.get(
        url,
        params=params,
        delay=delay,
        headers={
            "Accept": "application/json",
            "Referer": "https://jobs.ebayinc.com/us/en/search-results",
        },
    )
    if resp is None or resp.status_code != 200:
        code = getattr(resp, "status_code", "no response")
        print(f"      ebay: blocked or empty (status {code})")
        return []
    try:
        data = resp.json()
    except ValueError:
        print("      ebay: non-JSON response (Phenom block)")
        return []
    jobs = []
    for j in data.get("jobs") or []:
        d = j.get("data") or j
        jobs.append(
            Job(
                title=d.get("title", ""),
                company="eBay",
                location=d.get("cityStateCountry") or d.get("location", ""),
                url=d.get("applyUrl") or d.get("jobUrl", ""),
                source="ebay",
                matched_query=f"{keyword} @ eBay",
                description=d.get("description", "") or "",
            )
        )
    return jobs


# ── Qualcomm (Eightfold — best effort) ───────────────────────────────────────
def _qualcomm_search(keyword: str, location: str, cfg: dict, limit: int) -> list[Job]:
    url = "https://careers.qualcomm.com/api/apply/v2/jobs"
    delay = cfg.get("request_delay_seconds", 2.0)
    params = {
        "domain": "qualcomm.com",
        "start": 0,
        "num": min(limit, 20),
        "query": keyword,
        "location": location,
        "sort_by": "relevance",
    }
    resp = http.get(
        url,
        params=params,
        delay=delay,
        headers={
            "Accept": "application/json",
            "Referer": "https://careers.qualcomm.com/careers",
        },
    )
    if resp is None or resp.status_code != 200:
        code = getattr(resp, "status_code", "no response")
        print(f"      qualcomm: blocked or empty (status {code}) — Eightfold API locked")
        return []
    try:
        data = resp.json()
    except ValueError:
        return []
    jobs = []
    for p in data.get("positions") or []:
        jobs.append(
            Job(
                title=p.get("name", ""),
                company="Qualcomm",
                location=p.get("location", "") or ", ".join(p.get("locations", [])[:2]),
                url=p.get("canonicalPositionUrl") or p.get("positionUrl", ""),
                source="qualcomm",
                matched_query=f"{keyword} @ Qualcomm",
                description=p.get("job_description", "") or "",
            )
        )
    return jobs


# ── Texas Instruments (Oracle Recruiting Cloud / ORC) ────────────────────────
# careers.ti.com is a vanity domain that proxies to TI's Oracle Cloud pod. The
# public candidate API lives on the pod host. We scope to the India location
# facet (TI's India footprint is essentially Bengaluru) and let the experience
# filter drop the senior/lead roles. The job description (for that filter) needs
# a per-job detail fetch — it isn't in the list response.
TI = {
    "name": "Texas Instruments",
    "host": "https://edbz.fa.us2.oraclecloud.com",
    "site": "CX_1",
    "india_location_id": "300000000361484",  # "India" country facet id
    "apply_base": "https://careers.ti.com/job",
}


def _ti_search(keyword: str, cfg: dict, limit: int) -> list[Job]:
    from urllib.parse import quote

    delay = cfg.get("request_delay_seconds", 2.0)
    api = f"{TI['host']}/hcmRestApi/resources/latest"
    base = f"{api}/recruitingCEJobRequisitions"
    # The JD lives on a separate resource keyed by job id (ById finder).
    detail_base = f"{api}/recruitingCEJobRequisitionDetails"
    jobs: list[Job] = []
    offset = 0
    page_size = 25

    while offset < limit:
        # Oracle's finder needs literal ';' and ',' separators, so we build the
        # query string by hand and only percent-encode the keyword value.
        finder = (
            f"findReqs;siteNumber={TI['site']},keyword={quote(keyword)},"
            f"selectedLocationsFacet={TI['india_location_id']},"
            f"limit={page_size},offset={offset},sortBy=POSTING_DATES_DESC"
        )
        url = f"{base}?onlyData=true&expand=requisitionList.secondaryLocations&finder={finder}"
        resp = http.get(url, delay=delay, headers={"Accept": "application/json"})
        if resp is None or resp.status_code != 200:
            if offset == 0:
                code = getattr(resp, "status_code", "no response")
                print(f"      texas instruments: blocked or empty (status {code})")
            break
        try:
            items = resp.json().get("items") or []
        except ValueError:
            break
        reqs = items[0].get("requisitionList", []) if items else []
        if not reqs:
            break
        for r in reqs:
            jid = r.get("Id", "")
            detail = (
                f"{detail_base}?onlyData=true&expand=all&finder=ById;Id=%22{jid}%22,"
                f"siteNumber={TI['site']}"
                if jid
                else ""
            )
            jobs.append(
                Job(
                    title=r.get("Title", ""),
                    company=TI["name"],
                    location=r.get("PrimaryLocation", ""),
                    url=f"{TI['apply_base']}/{jid}" if jid else TI["host"],
                    source="ti",
                    posted=r.get("PostedDate", ""),
                    matched_query=f"{keyword} @ Texas Instruments",
                    detail_url=detail,
                )
            )
        offset += page_size
        time.sleep(delay)
    return jobs


def fetch_ti_detail(job: Job, cfg: dict) -> dict | None:
    """Fetch a TI (Oracle ORC) job's description for the experience filter."""
    if not job.detail_url:
        return None
    data = http.get_json(job.detail_url, delay=cfg.get("request_delay_seconds", 2.0))
    if not data:
        return None
    it = (data.get("items") or [{}])[0]
    raw = " ".join(
        filter(
            None,
            [it.get("ExternalDescriptionStr", ""), it.get("ExternalQualificationsStr", "")],
        )
    )
    text = re.sub(r"<[^>]+>", " ", html.unescape(raw))
    return {"seniority": "", "text": text}


# ── Greenhouse (public per-company board API) ────────────────────────────────
# The my.greenhouse.io/jobs aggregator requires a logged-in job-seeker account,
# so we can't scrape it headlessly. But every Greenhouse-hosted company exposes a
# PUBLIC board API (boards-api.greenhouse.io). We fan out over a curated list of
# companies that actually hire engineers in India, filter to the target cities +
# engineering titles, and fetch each survivor's JD for the experience filter.
# Add/remove companies here (token = the board slug in their careers URL).
GREENHOUSE = [
    {"token": "databricks", "name": "Databricks"},
    {"token": "gitlab", "name": "GitLab"},
    {"token": "twilio", "name": "Twilio"},
    {"token": "rubrik", "name": "Rubrik"},
    {"token": "stripe", "name": "Stripe"},
    {"token": "mongodb", "name": "MongoDB"},
    {"token": "samsara", "name": "Samsara"},
    {"token": "coinbase", "name": "Coinbase"},
    {"token": "airbnb", "name": "Airbnb"},
    {"token": "cloudflare", "name": "Cloudflare"},
    {"token": "figma", "name": "Figma"},
    {"token": "anthropic", "name": "Anthropic"},
    # Active Bengaluru / Hyderabad / Remote-India engineering boards:
    {"token": "zscaler", "name": "Zscaler"},
    {"token": "purestorage", "name": "Pure Storage"},
    {"token": "okta", "name": "Okta"},
    {"token": "razorpaysoftwareprivatelimited", "name": "Razorpay"},
    {"token": "groww", "name": "Groww"},
    {"token": "harnessinc", "name": "Harness"},
    {"token": "coupang", "name": "Coupang"},
    {"token": "elastic", "name": "Elastic"},
    {"token": "toast", "name": "Toast"},
    # Discovered via my.greenhouse.io India SWE / C++ search:
    {"token": "instead", "name": "Instead"},
    {"token": "ethoslife", "name": "Ethos Life"},
    {"token": "onetrust", "name": "OneTrust"},
    {"token": "connectwise", "name": "ConnectWise"},
    {"token": "6sense", "name": "6sense"},
    {"token": "conviva", "name": "Conviva"},
    {"token": "solarwinds", "name": "SolarWinds"},
    {"token": "sonicwall", "name": "SonicWall"},
    {"token": "alphagrepsecurities", "name": "AlphaGrep"},
    {"token": "preciselyinternationaljobs", "name": "Precisely"},
    {"token": "valtech", "name": "Valtech", "eu": True},
    {"token": "cognite", "name": "Cognite", "eu": True},
]

# ── Lever public boards (https://api.lever.co/v0/postings/<token>) ───────────
# Same "fetch the whole board, filter locally" model as Greenhouse. Tokens
# below were confirmed to return data; India-based ones survive the city
# location_filter, the rest contribute remote/global roles.
LEVER = [
    {"token": "cred", "name": "CRED"},
    {"token": "meesho", "name": "Meesho"},
    {"token": "mindtickle", "name": "Mindtickle"},
    {"token": "zeta", "name": "Zeta"},
    {"token": "gohighlevel", "name": "HighLevel"},
    {"token": "mistral", "name": "Mistral AI"},
]


def _lever_search(conf: dict, cfg: dict, loc_filter: list[str]) -> list[Job]:
    """One request per board: engineering jobs in target locations.

    Lever's public postings API has no server-side search, so we pull the full
    board and filter by location + engineering title locally. Descriptions ship
    in the same payload (descriptionPlain), so the experience filter needs no
    extra fetch."""
    token = conf["token"]
    delay = cfg.get("request_delay_seconds", 2.0)
    url = f"https://api.lever.co/v0/postings/{token}?mode=json"
    data = http.get_json(url, delay=delay)
    if not isinstance(data, list):
        return []
    jobs: list[Job] = []
    for j in data:
        cats = j.get("categories") or {}
        loc = cats.get("location", "") or ""
        all_locs = " ".join(cats.get("allLocations", []) or []) or loc
        low = (all_locs or loc).lower()
        if loc_filter and not any(f in low for f in loc_filter):
            continue
        title = j.get("text", "")
        if not _is_eng_role(title):
            continue
        desc = j.get("descriptionPlain", "") or _strip_tags(j.get("description", ""))
        jobs.append(
            Job(
                title=title,
                company=conf["name"],
                location=loc or all_locs,
                url=j.get("hostedUrl", "") or j.get("applyUrl", ""),
                source="lever",
                posted=str(j.get("createdAt", "") or ""),
                matched_query=f"{title} @ {conf['name']} (Lever)",
                description=desc,
            )
        )
    return jobs


def _strip_tags(s: str) -> str:
    return re.sub(r"<[^>]+>", " ", html.unescape(s or "")).strip()

_GH_ENG_TERMS = (
    "engineer", "developer", "software", "sde", "backend", "frontend",
    "full stack", "fullstack", "python", "c++", "embedded", "programmer", "sdet",
    "systems", "firmware", "kernel", "devops", "sre", "site reliability",
    "cloud", "infrastructure", "platform", "network", "security", "solutions architect",
    "member of technical staff", "technical staff", "mts", "datapath",
)

# Non-engineering roles that often surface on broad keyword searches (Amazon, Workday, Greenhouse).
_NON_ENG_TERMS = (
    "recruiter", "recruiting", "talent acquisition", "human resources",
    "account manager", "account executive", "sales ", "sales engineer", "pre-sales", "presales",
    "business analyst", "business systems", "financial analyst", "marketing",
    "customer service", "customer success", "technical support", "support engineer",
    "escalation engineer", "platform support", "servicenow", "gtm ",
    "technical services", "solutions consultant", "implementation consultant",
    "people operations", "people systems", "systems administrator",
    "warehouse", "logistics", "procurement", "legal", "counsel", "payroll", "tax ",
)


def _is_eng_role(title: str) -> bool:
    low = (title or "").lower()
    if any(bad in low for bad in _NON_ENG_TERMS):
        return False
    return any(t in low for t in _GH_ENG_TERMS)


def _greenhouse_search(conf: dict, cfg: dict, loc_filter: list[str]) -> list[Job]:
    """One request per board: returns India-located engineering jobs.

    The public board API has no server-side search, so it returns the company's
    entire job list; we filter by location + engineering title locally. The JD
    is fetched per-job (via detail_url) only for the survivors that reach the
    experience filter.
    """
    token = conf["token"]
    delay = cfg.get("request_delay_seconds", 2.0)
    api_host = "https://boards-api.eu.greenhouse.io" if conf.get("eu") else "https://boards-api.greenhouse.io"
    web_host = "https://job-boards.eu.greenhouse.io" if conf.get("eu") else "https://job-boards.greenhouse.io"
    url = f"{api_host}/v1/boards/{token}/jobs"
    data = http.get_json(url, delay=delay)
    if not data:
        return []
    jobs: list[Job] = []
    for j in data.get("jobs", []):
        loc = (j.get("location") or {}).get("name", "") or ""
        low = loc.lower()
        if loc_filter and not any(f in low for f in loc_filter):
            continue
        title = j.get("title", "")
        if not _is_eng_role(title):
            continue
        jid = j.get("id", "")
        abs_url = j.get("absolute_url", "") or (f"{web_host}/{token}/jobs/{jid}" if jid else "")
        jobs.append(
            Job(
                title=title,
                company=conf["name"],
                location=loc,
                url=abs_url,
                source="greenhouse",
                posted=j.get("first_published", "") or j.get("updated_at", ""),
                matched_query=f"{title} @ {conf['name']} (Greenhouse)",
                detail_url=f"{url}/{jid}?content=true" if jid else "",
            )
        )
    return jobs


_INERTIA_PAGE_RE = re.compile(r'data-page="([^"]+)"')


def _parse_my_greenhouse_props(body: str) -> dict | None:
    """Extract Inertia `props` from either a JSON response or an HTML `data-page` attribute."""
    raw = (body or "").strip()
    if not raw:
        return None
    if raw.startswith("{"):
        try:
            return (json.loads(raw) or {}).get("props")
        except ValueError:
            return None
    m = _INERTIA_PAGE_RE.search(raw)
    if not m:
        return None
    try:
        page_obj = json.loads(html.unescape(m.group(1)))
        return page_obj.get("props") if isinstance(page_obj, dict) else None
    except ValueError:
        return None


def _my_greenhouse_search(keywords: list[str], cfg: dict, max_pages: int = 2) -> list[Job]:
    """Authenticated cross-company search on https://my.greenhouse.io/jobs/search.

    Uses `MY_GREENHOUSE_COOKIE` from `.env` / environment when present. Fetches
    Inertia's `data-page` payload (avoiding brittle `x-inertia-version` hashes)
    and attaches the public `boards-api` `detail_url` so the experience filter
    and Dossier still receive full job descriptions.
    """
    import os
    from ..config import load_env

    load_env()
    cookie = os.getenv("MY_GREENHOUSE_COOKIE", "").strip()
    if not cookie:
        return []
    if cookie.lower().startswith("cookie:"):
        cookie = cookie.split(":", 1)[1].strip()

    delay = cfg.get("request_delay_seconds", 2.0)
    hours = cfg.get("posted_within_hours", 24)
    date_posted = "within_1_day" if hours <= 24 else "past_five_days"
    base_url = "https://my.greenhouse.io/jobs/search"

    jobs: list[Job] = []
    seen_ids: set[str] = set()

    for kw in keywords:
        for page in range(1, max_pages + 1):
            params = {
                "query": kw,
                "location": "India",
                "lat": "22.687581",
                "lon": "79.370366",
                "location_type": "country",
                "country_short_name": "IN",
                "date_posted": date_posted,
                "page": page,
            }
            resp = http.get(
                base_url,
                params=params,
                headers={"Cookie": cookie, "Accept": "text/html,application/xhtml+xml"},
                retries=1,
                delay=delay,
            )
            if resp is None:
                break
            if "/users/sign_in" in (resp.url or "") or resp.status_code in (401, 403):
                print(
                    "      ! my.greenhouse.io session cookie expired or invalid — "
                    "refresh MY_GREENHOUSE_COOKIE in .env (falling back to public boards)"
                )
                return jobs
            if resp.status_code != 200:
                break

            props = _parse_my_greenhouse_props(resp.text)
            if not props:
                break
            posts = props.get("jobPosts") or []
            if not posts:
                break

            for item in posts:
                jid = str(item.get("id") or "").strip()
                token = (item.get("urlToken") or "").strip()
                if not token and item.get("viewJobPath"):
                    parts = str(item["viewJobPath"]).strip("/").split("/")
                    if len(parts) >= 2 and parts[0] == "jobs":
                        token = parts[1]
                dedupe = f"{token}:{jid}" if (token or jid) else (item.get("publicUrl") or "")
                if not dedupe or dedupe in seen_ids:
                    continue
                seen_ids.add(dedupe)

                public_url = (item.get("publicUrl") or "").strip()
                if not public_url and token and jid:
                    public_url = f"https://job-boards.greenhouse.io/{token}/jobs/{jid}"
                is_eu = ".eu.greenhouse.io" in public_url
                api_host = "https://boards-api.eu.greenhouse.io" if is_eu else "https://boards-api.greenhouse.io"
                detail_url = f"{api_host}/v1/boards/{token}/jobs/{jid}?content=true" if (token and jid) else ""
                locs = ", ".join(item.get("locations") or []) or "India"

                jobs.append(
                    Job(
                        title=(item.get("title") or "").strip(),
                        company=(item.get("companyName") or token).strip(),
                        location=locs,
                        url=public_url,
                        source="greenhouse",
                        posted=(item.get("firstPublished") or "").strip(),
                        matched_query=f"{kw} @ MyGreenhouse",
                        description=(item.get("description") or "").strip(),
                        detail_url=detail_url,
                    )
                )

            if not props.get("moreResultsAvailable"):
                break
            time.sleep(delay)

    return jobs


def fetch_greenhouse_detail(job: Job, cfg: dict) -> dict | None:
    """Fetch a Greenhouse job's JD (HTML) and strip it to text for the filter."""
    if not job.detail_url:
        return None
    data = http.get_json(job.detail_url, delay=cfg.get("request_delay_seconds", 2.0))
    if not data:
        return None
    content = data.get("content", "") or ""
    text = re.sub(r"<[^>]+>", " ", html.unescape(content))
    return {"seniority": "", "text": text}


# ── Orchestration ────────────────────────────────────────────────────────────
def scrape_all(cfg: dict) -> list[Job]:
    from concurrent.futures import ThreadPoolExecutor

    cc = cfg.get("companies", {})
    if not cc.get("enabled"):
        return []
    keywords = cc.get("keywords", [])
    loc_filter = [s.lower() for s in cc.get("location_filter", [])]
    per_company = cc.get("max_per_company", 60)
    ms_location = cc.get("microsoft_location", "India")
    workday_country = cc.get("workday_country", "India")
    eng_only = cc.get("engineering_only", True)

    out: list[Job] = []

    def _loc_ok(job: Job) -> bool:
        if not loc_filter:
            return True
        return any(f in (job.location or "").lower() for f in loc_filter)

    def _keep(job: Job) -> bool:
        return _loc_ok(job) and (not eng_only or _is_eng_role(job.title))

    for key, conf in WORKDAY.items():
        if not cc.get(key):
            continue
        found: list[Job] = []
        for kw in keywords:
            print(f"  [{conf['name']}] '{kw}' in {workday_country} (Workday) ...")
            try:
                found += _workday_search(conf, kw, cfg, per_company, workday_country)
            except http.HostBlockedError as exc:
                print(f"      ! {conf['name']} circuit-breaker ({exc}) — skipping remaining keywords")
                break
            except Exception as exc:
                print(f"      ! {conf['name']} error: {exc}")
        kept = [j for j in found if _keep(j)]
        print(f"      → {len(found)} raw, {len(kept)} matching target locations/roles")
        out += kept

    if cc.get("microsoft"):
        found = []
        for kw in keywords:
            print(f"  [Microsoft] '{kw}' in {ms_location} ...")
            try:
                found += _microsoft_search(kw, ms_location, cfg, per_company)
            except http.HostBlockedError as exc:
                print(f"      ! Microsoft circuit-breaker ({exc}) — skipping remaining keywords")
                break
            except Exception as exc:
                print(f"      ! Microsoft error: {exc}")
        kept = [j for j in found if _keep(j)]
        print(f"      → {len(found)} raw, {len(kept)} matching target locations/roles")
        out += kept

    if cc.get("amazon"):
        found = []
        for kw in keywords:
            print(f"  [Amazon] '{kw}' in India ...")
            try:
                found += _amazon_search(kw, cfg, per_company)
            except http.HostBlockedError as exc:
                print(f"      ! Amazon circuit-breaker ({exc}) — skipping remaining keywords")
                break
            except Exception as exc:
                print(f"      ! Amazon error: {exc}")
        kept = [j for j in found if _keep(j)]
        print(f"      → {len(found)} raw, {len(kept)} matching target locations/roles")
        out += kept

    if cc.get("ebay"):
        found = []
        for kw in keywords:
            print(f"  [eBay] '{kw}' ...")
            try:
                batch = _ebay_search(kw, cfg, per_company)
                found += batch
                if not batch:
                    break
            except http.HostBlockedError as exc:
                print(f"      ! eBay circuit-breaker ({exc}) — skipping remaining keywords")
                break
            except Exception as exc:
                print(f"      ! eBay error: {exc}")
                break
        kept = [j for j in found if _keep(j)]
        print(f"      → {len(found)} raw, {len(kept)} matching target locations/roles")
        out += kept

    if cc.get("qualcomm"):
        found = []
        for kw in keywords:
            print(f"  [Qualcomm] '{kw}' ...")
            try:
                batch = _qualcomm_search(kw, cc.get("qualcomm_location", "India"), cfg, per_company)
                found += batch
                if not batch:
                    break
            except http.HostBlockedError as exc:
                print(f"      ! Qualcomm circuit-breaker ({exc}) — skipping remaining keywords")
                break
            except Exception as exc:
                print(f"      ! Qualcomm error: {exc}")
                break
        kept = [j for j in found if _keep(j)]
        print(f"      → {len(found)} raw, {len(kept)} matching target locations/roles")
        out += kept

    if cc.get("ti"):
        found = []
        for kw in keywords:
            print(f"  [Texas Instruments] '{kw}' in India (Oracle ORC) ...")
            try:
                found += _ti_search(kw, cfg, per_company)
            except http.HostBlockedError as exc:
                print(f"      ! Texas Instruments circuit-breaker ({exc}) — skipping remaining keywords")
                break
            except Exception as exc:
                print(f"      ! Texas Instruments error: {exc}")
        kept = [j for j in found if _keep(j)]
        print(f"      → {len(found)} raw, {len(kept)} matching target locations/roles")
        out += kept

    if cc.get("greenhouse"):
        print(f"  [Greenhouse] querying {len(GREENHOUSE)} boards ...")
        found = []

        def _one_gh(conf: dict) -> list[Job]:
            try:
                return _greenhouse_search(conf, cfg, loc_filter)
            except Exception as exc:
                print(f"      ! Greenhouse {conf['name']} error: {exc}")
                return []

        with ThreadPoolExecutor(max_workers=6) as pool:
            for res in pool.map(_one_gh, GREENHOUSE):
                found += res
        print(f"      → {len(found)} eng jobs across {len(GREENHOUSE)} boards")
        out += found

        # Authenticated cross-company search on my.greenhouse.io when MY_GREENHOUSE_COOKIE is set.
        my_gh_raw = _my_greenhouse_search(keywords, cfg)
        if my_gh_raw:
            my_gh_kept = [j for j in my_gh_raw if _keep(j)]
            print(f"  [MyGreenhouse] → {len(my_gh_raw)} raw, {len(my_gh_kept)} matching target locations/roles")
            out += my_gh_kept

    if cc.get("lever"):
        print(f"  [Lever] querying {len(LEVER)} boards ...")
        found = []

        def _one_lever(conf: dict) -> list[Job]:
            try:
                return _lever_search(conf, cfg, loc_filter)
            except Exception as exc:
                print(f"      ! Lever {conf['name']} error: {exc}")
                return []

        with ThreadPoolExecutor(max_workers=6) as pool:
            for res in pool.map(_one_lever, LEVER):
                found += res
        print(f"      → {len(found)} eng jobs across {len(LEVER)} boards")
        out += found

    return out


def fetch_detail(job: Job, cfg: dict) -> dict | None:
    """Generic detail fetch dispatched by source (used by the experience filter)."""
    if job.source in WORKDAY:  # nvidia / target / intel / adobe
        return fetch_workday_detail(job, cfg)
    if job.source == "ti":
        return fetch_ti_detail(job, cfg)
    if job.source == "greenhouse":
        return fetch_greenhouse_detail(job, cfg)
    if job.source == "lever" and job.description:
        return {"seniority": "", "text": job.description}
    # Microsoft/eBay/Qualcomm descriptions are already on the Job when available.
    if job.description:
        return {"seniority": job.seniority, "text": job.description}
    return None
