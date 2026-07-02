#!/usr/bin/env python3
"""Daily job scraper — entry point.

Usage:
  python run.py            # full run: scrape, add to tracker, email digest
  python run.py --dry-run  # scrape + build digest only; no tracker/email writes
"""
import sys

from jobscraper.runner import run

if __name__ == "__main__":
    dry = "--dry-run" in sys.argv or "-n" in sys.argv
    count = run(dry_run=dry)
    print(f"\nDone. {count} new job(s).")
