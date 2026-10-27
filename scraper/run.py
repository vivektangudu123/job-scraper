#!/usr/bin/env python3
"""Daily job scraper — entry point.

Usage:
  python run.py                          # legacy single-user run (config.yaml)
  python run.py --profile amit           # one person (profiles/amit.yaml)
  python run.py --profile amit --profile rajni   # several people
  python run.py --all                    # everyone in profiles/*.yaml
  python run.py --all --dry-run          # scrape + build digests, no email/tracker

Each profile is a complete, standalone search config plus `name` and
`email_to`. Each person gets their own seen-list (data/seen/<name>.json),
their own digest (data/digests/<name>.html), and their own email.
"""
import argparse
import sys

from jobscraper.config import (
    digest_file_for,
    load_profile,
    resolve_profiles,
    seen_file_for,
)
from jobscraper.runner import run


def main() -> int:
    ap = argparse.ArgumentParser(description="Daily job scraper.")
    ap.add_argument("--profile", "-p", action="append", default=[],
                    help="Profile name (repeatable), e.g. -p amit -p rajni.")
    ap.add_argument("--all", "-a", action="store_true",
                    help="Run every profile in profiles/.")
    ap.add_argument("--dry-run", "-n", action="store_true",
                    help="Scrape + build digest only; no tracker/email writes.")
    args = ap.parse_args()

    # Bare `python run.py` (no --all / --profile) → legacy single-user config.yaml.
    if not args.all and not args.profile:
        count = run(dry_run=args.dry_run)
        print(f"\nDone. {count} new job(s).")
        return 0

    try:
        paths = resolve_profiles(args.profile, run_all=args.all)
    except (FileNotFoundError, ValueError) as exc:
        print(f"Error: {exc}")
        return 1

    # --all / --profile was requested but nothing matched — don't silently fall
    # back to a full legacy scrape; tell the user their profiles/ folder is empty.
    if not paths:
        print("No profiles found in profiles/ — add a <name>.yaml first "
              "(see profiles/README.md).")
        return 1

    print(f"Running {len(paths)} profile(s): {', '.join(p.stem for p in paths)}\n")
    grand_total = 0
    for path in paths:
        cfg = load_profile(path)
        slug = cfg["_slug"]
        count = run(
            cfg,
            dry_run=args.dry_run,
            seen_file=seen_file_for(slug),
            digest_file=digest_file_for(slug),
            email_to=cfg["email_to"],
            name=cfg["name"],
            profile=slug,
        )
        grand_total += count
        print(f"--- {cfg['name']}: {count} new job(s) ---\n")

    print(f"Done. {grand_total} new job(s) across {len(paths)} profile(s).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
