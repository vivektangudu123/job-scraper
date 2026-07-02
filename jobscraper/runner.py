"""Orchestrates a daily run: scrape → dedupe → track → email."""
from __future__ import annotations

import json
import time

from . import digest, emailer, experience, tracker
from .config import (
    DATA_DIR,
    DIGEST_FILE,
    SEEN_FILE,
    load_config,
    load_email_config,
)
from .models import Job
from .sources import SCRAPERS, boards, companies, linkedin


def _load_seen() -> dict:
    if SEEN_FILE.exists():
        try:
            with open(SEEN_FILE, "r", encoding="utf-8") as fh:
                return json.load(fh)
        except (ValueError, OSError):
            return {}
    return {}


def _save_seen(seen: dict) -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    with open(SEEN_FILE, "w", encoding="utf-8") as fh:
        json.dump(seen, fh, indent=2)


def _passes_filters(job: Job, blocklist: list[str]) -> bool:
    title = (job.title or "").lower()
    if not job.title or not job.url:
        return False
    return not any(bad.lower() in title for bad in blocklist)


def run(*, dry_run: bool = False) -> int:
    cfg = load_config()
    blocklist = cfg.get("title_blocklist", [])
    enabled = [s for s, on in cfg.get("sources", {}).items() if on and s in SCRAPERS]

    print(f"Sources: {', '.join(enabled) or '(none)'}")
    print(f"Keywords: {len(cfg['keywords'])}  Locations: {len(cfg['locations'])}\n")

    seen = _load_seen()
    collected: dict[str, Job] = {}  # dedupe_key -> Job (this run)

    for source in enabled:
        scrape = SCRAPERS[source]
        for keyword in cfg["keywords"]:
            for location in cfg["locations"]:
                print(f"  [{source}] '{keyword}' in {location.split(',')[0]} ...")
                try:
                    found = scrape(keyword, location, cfg)
                except Exception as exc:  # never let one query kill the run
                    print(f"      ! {source} error: {exc}")
                    found = []
                for job in found:
                    if not _passes_filters(job, blocklist):
                        continue
                    key = job.dedupe_key()
                    if key not in collected:
                        collected[key] = job
                print(f"      → {len(found)} raw")
                time.sleep(cfg.get("request_delay_seconds", 2.0))

    # Company career-site scrapers (NVIDIA, Target, Microsoft, eBay, Qualcomm).
    if cfg.get("companies", {}).get("enabled"):
        print("\n  --- company career sites ---")
        try:
            company_jobs = companies.scrape_all(cfg)
        except Exception as exc:
            print(f"  ! company scrape error: {exc}")
            company_jobs = []
        for job in company_jobs:
            if not _passes_filters(job, blocklist):
                continue
            key = job.dedupe_key()
            if key not in collected:
                collected[key] = job

    # Remote-job aggregator boards (RemoteOK, Remotive, Wellfound, YC).
    if cfg.get("boards", {}).get("enabled"):
        print("\n  --- remote job boards ---")
        try:
            board_jobs = boards.scrape_all(cfg)
        except Exception as exc:
            print(f"  ! board scrape error: {exc}")
            board_jobs = []
        for job in board_jobs:
            if not _passes_filters(job, blocklist):
                continue
            key = job.dedupe_key()
            if key not in collected:
                collected[key] = job

    # New = not seen in any previous run.
    new_jobs = [job for key, job in collected.items() if key not in seen]
    print(f"\nCollected {len(collected)} unique, {len(new_jobs)} new since last run.")

    # Collapse the same role reposted under multiple location tags (common with
    # staffing agencies) — keep one per (company, title).
    if cfg.get("dedupe_by_company_title", True):
        deduped, ct_seen = [], set()
        for job in new_jobs:
            ck = f"{job.company.strip().lower()}|{job.title.strip().lower()}"
            if ck in ct_seen:
                continue
            ct_seen.add(ck)
            deduped.append(job)
        if len(deduped) != len(new_jobs):
            print(f"Collapsed agency reposts: {len(new_jobs)} → {len(deduped)} "
                  f"(by company+title).")
        new_jobs = deduped

    # Experience-level filter (keep only SDE-1 / entry-level roles).
    ef = cfg.get("experience_filter", {})
    if ef.get("enabled") and new_jobs:
        limit = ef.get("max_detail_fetches", 300)
        state = {"fetches": 0}

        def fetch_detail(job: Job):
            if state["fetches"] >= limit:
                return None
            state["fetches"] += 1
            if job.source == "linkedin":
                return linkedin.fetch_detail(job.url, cfg)
            return companies.fetch_detail(job, cfg)

        kept, dropped = [], 0
        print(f"Applying experience filter (max {ef.get('max_years', 2)}y)...")
        for job in new_jobs:
            keep, reason = experience.evaluate(job, cfg, fetch_detail)
            if keep:
                job.exp_reason = reason
                kept.append(job)
            else:
                dropped += 1
        print(
            f"Experience filter: kept {len(kept)}, dropped {dropped} "
            f"({state['fetches']} detail fetches)."
        )
        new_jobs = kept

    # Build + save digest regardless of email config.
    html_body = digest.build_html(new_jobs)
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    with open(DIGEST_FILE, "w", encoding="utf-8") as fh:
        fh.write(html_body)
    print(f"Digest written to {DIGEST_FILE}")

    if dry_run:
        print("\n[dry-run] Not writing to tracker, seen-list, or email.")
        return len(new_jobs)

    # Feed the job-tracker.
    if cfg.get("write_to_tracker", True) and new_jobs:
        added = tracker.add_jobs(new_jobs)
        print(f"Added {added} job(s) to the Job Tracker (status: bookmarked).")

    # Email.
    email_cfg = load_email_config()
    if email_cfg:
        try:
            emailer.send(html_body, email_cfg, len(new_jobs))
            print(f"Emailed digest to {email_cfg['EMAIL_TO']}.")
        except Exception as exc:
            print(f"! Email failed ({exc}). Digest still saved to {DIGEST_FILE}.")
    else:
        print("! Email not configured (.env missing/incomplete) — skipped sending. "
              "See .env.example.")

    # Mark everything from this run as seen so tomorrow only shows new postings.
    run_stamp = time.strftime("%Y-%m-%d")
    for key in collected:
        seen[key] = run_stamp
    _save_seen(seen)
    print(f"Seen-list now tracks {len(seen)} jobs.")

    return len(new_jobs)
