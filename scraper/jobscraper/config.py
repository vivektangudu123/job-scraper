"""Load config.yaml and the optional .env email settings."""
from __future__ import annotations

import os
from pathlib import Path

import yaml
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
REPO_ROOT = ROOT.parent
DATA_DIR = ROOT / "data"
CONFIG_FILE = ROOT / "config.yaml"
# One YAML per person (up to 10). Each is a complete, standalone search config
# plus `name` and `email_to`. See profiles/README.md.
PROFILES_DIR = ROOT / "profiles"
# The merged repo keeps one .env at the root so Dossier and the scraper share
# SMTP / Dossier settings. A scraper-local .env still wins when present.
ENV_FILES = (ROOT / ".env", REPO_ROOT / ".env")
# Where the legacy Frictionless job-tracker keeps its data (repo root).
TRACKER_DATA_FILE = REPO_ROOT / ".ui" / "storage" / "job-tracker" / "data" / "data.json"
# Legacy single-user paths (still used when run without a profile).
SEEN_FILE = DATA_DIR / "seen_jobs.json"
DIGEST_FILE = DATA_DIR / "digest.html"
PENDING_DOSSIER_FILE = DATA_DIR / "pending_dossier.json"
# Per-profile state lives under these dirs, keyed by the profile's file stem.
SEEN_DIR = DATA_DIR / "seen"
DIGEST_DIR = DATA_DIR / "digests"
PENDING_DOSSIER_DIR = DATA_DIR / "pending_dossier"

MAX_PROFILES = 10


def _apply_defaults(cfg: dict) -> dict:
    cfg.setdefault("keywords", [])
    cfg.setdefault("locations", [])
    cfg.setdefault("posted_within_hours", 24)
    cfg.setdefault("sources", {"linkedin": True})
    cfg.setdefault("max_pages", 3)
    cfg.setdefault("request_delay_seconds", 2.0)
    cfg.setdefault("title_blocklist", [])
    cfg.setdefault("seen_retention_days", 90)
    cfg.setdefault("write_to_tracker", True)
    # Env override (used by the remote/Docker run, which is email-only and has no
    # local job-tracker to feed): WRITE_TO_TRACKER=false disables the tracker write.
    env_wtt = os.getenv("WRITE_TO_TRACKER")
    if env_wtt is not None:
        cfg["write_to_tracker"] = env_wtt.strip().lower() not in ("0", "false", "no", "off", "")
    return cfg


def load_config() -> dict:
    """Load the legacy single-user config.yaml."""
    with open(CONFIG_FILE, "r", encoding="utf-8") as fh:
        cfg = yaml.safe_load(fh) or {}
    return _apply_defaults(cfg)


def list_profiles() -> list[Path]:
    """Return every profile YAML in profiles/ (sorted)."""
    if not PROFILES_DIR.exists():
        return []
    return sorted(p for p in PROFILES_DIR.glob("*.yaml") if not p.name.startswith("_"))


def resolve_profiles(names: list[str] | None, *, run_all: bool) -> list[Path]:
    """Turn --profile names / --all into a list of profile file paths."""
    available = {p.stem: p for p in list_profiles()}
    if run_all:
        paths = list(available.values())
    elif names:
        paths = []
        for n in names:
            stem = Path(n).stem  # accept "amit" or "amit.yaml" or a full path
            if stem not in available:
                raise FileNotFoundError(
                    f"No profile '{stem}' in {PROFILES_DIR} "
                    f"(have: {', '.join(sorted(available)) or 'none'})"
                )
            paths.append(available[stem])
    else:
        return []
    if len(paths) > MAX_PROFILES:
        raise ValueError(f"Too many profiles ({len(paths)}); max is {MAX_PROFILES}.")
    return paths


def load_profile(path: Path) -> dict:
    """Load one standalone profile YAML into a ready-to-run config dict."""
    with open(path, "r", encoding="utf-8") as fh:
        cfg = yaml.safe_load(fh) or {}
    cfg = _apply_defaults(cfg)
    slug = Path(path).stem
    cfg["_slug"] = slug
    cfg.setdefault("name", slug)
    if not cfg.get("email_to"):
        raise ValueError(f"Profile '{slug}' is missing required 'email_to'.")
    return cfg


def seen_file_for(slug: str) -> Path:
    return SEEN_DIR / f"{slug}.json"


def digest_file_for(slug: str) -> Path:
    return DIGEST_DIR / f"{slug}.html"


def pending_dossier_file_for(slug: str | None) -> Path:
    if slug:
        return PENDING_DOSSIER_DIR / f"{slug}.json"
    return PENDING_DOSSIER_FILE


def load_env() -> None:
    """Load a scraper-local .env first, then the repo-root one.

    Values already in the process environment win, so Docker/GitHub Actions
    secrets are not overridden by a committed-by-accident .env file; a
    scraper-local file wins over the shared root file.
    """
    for env_file in ENV_FILES:
        if env_file.exists():
            load_dotenv(env_file, override=False)


def load_email_config() -> dict | None:
    """Return shared SMTP settings from .env, or None if not configured.

    EMAIL_TO is optional here — with profiles the recipient comes from each
    profile's `email_to`. It's only used as a fallback for the legacy run.
    """
    load_env()
    required = ["SMTP_HOST", "SMTP_PORT", "SMTP_USER", "SMTP_PASS", "EMAIL_FROM"]
    values = {k: os.getenv(k, "").strip() for k in required}
    values["EMAIL_TO"] = os.getenv("EMAIL_TO", "").strip()  # optional fallback
    # Treat the placeholder template values as "not configured".
    if not all(values[k] for k in required):
        return None
    low_pass = values["SMTP_PASS"].lower()
    placeholder_markers = ("paste", "your16char", "app_password", "xxxx", "16char")
    if any(m in low_pass for m in placeholder_markers):
        return None
    if values["SMTP_USER"].lower().startswith("your."):
        return None
    values["SMTP_PORT"] = int(values["SMTP_PORT"])
    return values
