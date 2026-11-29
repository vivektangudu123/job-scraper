"""Orchestrates a daily run: scrape → dedupe → filter → review queue → email."""
from __future__ import annotations

import datetime as _dt
import json
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import digest, dossier, emailer, experience, tracker
from .config import (
    DIGEST_FILE,
    SEEN_FILE,
    load_config,
    load_email_config,
    pending_dossier_file_for,
)
from .models import Job
from .sources import SCRAPERS, boards, companies, http, linkedin

MAX_PENDING_DOSSIER = 500


def _load_seen(seen_file: Path, *, fallback_seed: Path | None = None) -> dict:
    target = seen_file
    if not target.exists() and fallback_seed and fallback_seed.exists():
        print(f"Seeding {seen_file.name} from existing {fallback_seed.name} so old jobs aren't re-sent.")
        target = fallback_seed
    if target.exists():
        try:
            with open(target, "r", encoding="utf-8") as fh:
                data = json.load(fh)
                return data if isinstance(data, dict) else {}
        except (ValueError, OSError):
            return {}
    return {}


def _prune_seen(seen: dict, retention_days: int | None, today: _dt.date | None = None) -> dict:
    """Drop seen-list entries older than `retention_days` (<= 0 disables pruning)."""
    if not retention_days or retention_days <= 0:
        return seen
    cutoff = ((today or _dt.date.today()) - _dt.timedelta(days=retention_days)).isoformat()
    pruned: dict = {}
    for key, stamp in seen.items():
        if not isinstance(stamp, str) or len(stamp) < 10 or stamp[:10] >= cutoff:
            pruned[key] = stamp
    return pruned


def _save_seen(seen: dict, seen_file: Path) -> None:
    seen_file.parent.mkdir(parents=True, exist_ok=True)
    with open(seen_file, "w", encoding="utf-8") as fh:
        json.dump(seen, fh, indent=2)


def _load_pending_dossier(pending_file: Path) -> list[Job]:
    if not pending_file.exists():
        return []
    try:
        with open(pending_file, "r", encoding="utf-8") as fh:
            raw = json.load(fh)
        if not isinstance(raw, list):
            return []
        return [Job.from_dict(item) for item in raw if isinstance(item, dict) and item.get("title") and item.get("url")]
    except (ValueError, OSError, TypeError):
        return []


def _save_pending_dossier(jobs: list[Job], pending_file: Path) -> None:
    if not jobs:
        if pending_file.exists():
            try:
                pending_file.unlink()
            except OSError:
                pass
        return
    pending_file.parent.mkdir(parents=True, exist_ok=True)
    capped = jobs[-MAX_PENDING_DOSSIER:]
    with open(pending_file, "w", encoding="utf-8") as fh:
        json.dump([j.to_dict() for j in capped], fh, indent=2)


def _passes_filters(job: Job, blocklist: list[str]) -> bool:
    title = (job.title or "").lower()
    if not job.title or not job.url:
        return False
    return not any(bad.lower() in title for bad in blocklist)


def _is_seen(job: Job, seen: dict) -> bool:
    return job.dedupe_key() in seen or job.legacy_dedupe_key() in seen


def run(
    cfg: dict | None = None,
    *,
    dry_run: bool = False,
    seen_file: Path | None = None,
    digest_file: Path | None = None,
    pending_file: Path | None = None,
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
    slug = profile or cfg.get("_slug", "")
    seen_file = seen_file or SEEN_FILE
    digest_file = digest_file or DIGEST_FILE
    pending_file = pending_file or pending_dossier_file_for(slug or None)
    blocklist = cfg.get("title_blocklist", [])
    enabled = [s for s, on in cfg.get("sources", {}).items() if on and s in SCRAPERS]

    if name:
        print(f"=== Profile: {name} → {email_to} ===")
    print(f"Sources: {', '.join(enabled) or '(none)'}")
    print(f"Keywords: {len(cfg['keywords'])}  Locations: {len(cfg['locations'])}\n")

    http.reset_blocked_hosts()
    fallback_seed = SEEN_FILE if seen_file != SEEN_FILE else None
    seen = _load_seen(seen_file, fallback_seed=fallback_seed)
    collected: dict[str, Job] = {}  # dedupe_key -> Job (this run)

    def _collect(items: list[Job]) -> None:
        for job in items:
            if not _passes_filters(job, blocklist):
                continue
            key = job.dedupe_key()
            if key not in collected:
                collected[key] = job

    # Scrape job boards, company portals, and remote boards concurrently across
    # independent fuente groups (each source still paces its own host requests).
    def _scrape_boards_group() -> list[Job]:
        out: list[Job] = []
        for source in enabled:
            scrape = SCRAPERS[source]
            consecutive_empty_blocked = 0
            for keyword in cfg["keywords"]:
                for location in cfg["locations"]:
                    print(f"  [{source}] '{keyword}' in {location.split(',')[0]} ...")
                    try:
                        found = scrape(keyword, location, cfg)
                    except http.HostBlockedError as exc:
                        print(f"      ! {source} circuit-breaker tripped ({exc}) — skipping remaining queries")
                        consecutive_empty_blocked = 999
                        break
                    except Exception as exc:  # never let one query kill the run
                        print(f"      ! {source} error: {exc}")
                        found = []
                    out.extend(found)
                    print(f"      → {len(found)} raw")
                    if not found and source in ("indeed", "naukri"):
                        consecutive_empty_blocked += 1
                        if consecutive_empty_blocked >= 2:
                            print(f"      ! {source} returned 0 twice in a row (likely bot-blocked) — skipping remaining queries")
                            break
                    else:
                        consecutive_empty_blocked = 0
                if consecutive_empty_blocked >= 2:
                    break
        return out

    def _scrape_companies_group() -> list[Job]:
        if not cfg.get("companies", {}).get("enabled"):
            return []
        print("\n  --- company career sites ---")
        try:
            return companies.scrape_all(cfg)
        except Exception as exc:
            print(f"  ! company scrape error: {exc}")
            return []

    def _scrape_remote_group() -> list[Job]:
        if not cfg.get("boards", {}).get("enabled"):
            return []
        print("\n  --- remote job boards ---")
        try:
            return boards.scrape_all(cfg)
        except Exception as exc:
            print(f"  ! board scrape error: {exc}")
            return []

    with ThreadPoolExecutor(max_workers=3) as pool:
        f_boards = pool.submit(_scrape_boards_group)
        f_companies = pool.submit(_scrape_companies_group)
        f_remote = pool.submit(_scrape_remote_group)
        _collect(f_boards.result())
        _collect(f_companies.result())
        _collect(f_remote.result())

    # New = not seen in any previous run.
    new_jobs = [job for job in collected.values() if not _is_seen(job, seen)]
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
            try:
                if job.source == "linkedin":
                    return linkedin.fetch_detail(job.url, cfg)
                return companies.fetch_detail(job, cfg)
            except Exception as exc:
                print(f"      ! detail fetch skipped ({job.source}): {exc}")
                return None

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

    dossier_cfg = cfg.get("dossier") or {}
    dossier_enabled = dossier_cfg.get("enabled", True)
    dossier_url = dossier.configured_dossier_url() if dossier_enabled else None

    # Build + save digest regardless of email config.
    html_body = digest.build_html(new_jobs, name=name, dossier_url=dossier_url)
    digest_file.parent.mkdir(parents=True, exist_ok=True)
    with open(digest_file, "w", encoding="utf-8") as fh:
        fh.write(html_body)
    print(f"Digest written to {digest_file}")

    # Hand the new postings (plus any buffered postings from an earlier failed
    # push) to Dossier's Review queue. Nothing is drafted or sent automatically.
    prior_pending = _load_pending_dossier(pending_file) if (dossier_enabled and not dry_run) else []
    if prior_pending:
        print(f"Retrying {len(prior_pending)} buffered job(s) from an earlier failed Dossier push...")
    merged_for_dossier: dict[str, Job] = {}
    for job in (*prior_pending, *new_jobs):
        merged_for_dossier[job.dedupe_key()] = job
    to_push = list(merged_for_dossier.values())

    outcome, unsent = dossier.push_jobs_detailed(
        to_push,
        profile=slug,
        enabled=dossier_enabled,
        dry_run=dry_run,
    )
    if not dry_run and dossier_enabled:
        if outcome == "ok":
            _save_pending_dossier([], pending_file)
        elif outcome == "failed":
            _save_pending_dossier(unsent, pending_file)
            print(f"Buffered {len(unsent)} job(s) in {pending_file} to retry on the next run.")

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

    # Mark everything from this run as seen, and prune entries older than retention window.
    run_stamp = time.strftime("%Y-%m-%d")
    for key in collected:
        seen[key] = run_stamp
    before_prune = len(seen)
    seen = _prune_seen(seen, cfg.get("seen_retention_days", 90))
    _save_seen(seen, seen_file)
    pruned_note = f" (pruned {before_prune - len(seen)} expired)" if len(seen) < before_prune else ""
    print(f"Seen-list now tracks {len(seen)} jobs{pruned_note}.")

    return len(new_jobs)
