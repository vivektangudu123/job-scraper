"""Orchestrates a daily run: scrape → dedupe → track → review queue → email."""
from __future__ import annotations

import json
import time

from pathlib import Path

from . import digest, dossier, emailer, experience, tracker
from .config import (
    DIGEST_FILE,
    SEEN_FILE,
    load_config,
    load_email_config,
)
from .models import Job
from .sources import SCRAPERS, boards, companies, linkedin


def _load_seen(seen_file: Path) -> dict:
    if seen_file.exists():
        try:
            with open(seen_file, "r", encoding="utf-8") as fh:
                return json.load(fh)
        except (ValueError, OSError):
            return {}
    return {}


def _save_seen(seen: dict, seen_file: Path) -> None:
    seen_file.parent.mkdir(parents=True, exist_ok=True)
    with open(seen_file, "w", encoding="utf-8") as fh:
        json.dump(seen, fh, indent=2)


def _passes_filters(job: Job, blocklist: list[str]) -> bool:
    title = (job.title or "").lower()
    if not job.title or not job.url:
        return False
    return not any(bad.lower() in title for bad in blocklist)


def run(
    cfg: dict | None = None,
    *,
    dry_run: bool = False,
    seen_file: Path | None = None,
    digest_file: Path | None = None,
    email_to: str | None = None,
    name: str | None = None,
    profile: str = "",
) -> int:
    """Run one scrape pass.

    With no args this runs the legacy single-user config.yaml. Pass a profile
    `cfg` (plus its own seen_file/digest_file/email_to/name) to run one person.
    """
    if cfg is None:
        cfg = load_config()
    seen_file = seen_file or SEEN_FILE
    digest_file = digest_file or DIGEST_FILE
    blocklist = cfg.get("title_blocklist", [])
    enabled = [s for s, on in cfg.get("sources", {}).items() if on and s in SCRAPERS]

    if name:
        print(f"=== Profile: {name} → {email_to} ===")
    print(f"Sources: {', '.join(enabled) or '(none)'}")
    print(f"Keywords: {len(cfg['keywords'])}  Locations: {len(cfg['locations'])}\n")

    seen = _load_seen(seen_file)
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
    html_body = digest.build_html(new_jobs, name=name)
    digest_file.parent.mkdir(parents=True, exist_ok=True)
    with open(digest_file, "w", encoding="utf-8") as fh:
        fh.write(html_body)
    print(f"Digest written to {digest_file}")

    # Hand the new postings to Dossier's Review queue. This is a proposal, not
    # an application: nothing is drafted or sent until a person approves it.
    dossier_cfg = cfg.get("dossier") or {}
    dossier.push_jobs(
        new_jobs,
        profile=profile or cfg.get("_slug", ""),
        enabled=dossier_cfg.get("enabled", True),
        dry_run=dry_run,
    )

    if dry_run:
        print("\n[dry-run] Not writing to tracker, seen-list, or email.")
        return len(new_jobs)

    # Feed the job-tracker.
    if cfg.get("write_to_tracker", True) and new_jobs:
        added = tracker.add_jobs(new_jobs)
        print(f"Added {added} job(s) to the Job Tracker (status: bookmarked).")

    # Email. Recipient comes from the profile (email_to); fall back to .env EMAIL_TO.
    email_cfg = load_email_config()
    recipient = email_to or (email_cfg or {}).get("EMAIL_TO")
    if emailer.is_blocked_recipient(recipient):
        print(f"! HARD RULE: not emailing blocked domain ({recipient}) from this run. "
              f"Digest saved to {digest_file}.")
    elif email_cfg and recipient:
        try:
            emailer.send(html_body, email_cfg, len(new_jobs), to_addr=recipient, name=name)
            print(f"Emailed digest to {recipient}.")
        except Exception as exc:
            print(f"! Email failed ({exc}). Digest still saved to {digest_file}.")
    else:
        print("! Email not configured (.env missing/incomplete, or no recipient) — "
              "skipped sending. See .env.example.")

    # Mark everything from this run as seen so tomorrow only shows new postings.
    run_stamp = time.strftime("%Y-%m-%d")
    for key in collected:
        seen[key] = run_stamp
    _save_seen(seen, seen_file)
    print(f"Seen-list now tracks {len(seen)} jobs.")

    return len(new_jobs)
