"""Load config.yaml and the optional .env email settings."""
from __future__ import annotations

import os
from pathlib import Path

import yaml
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
CONFIG_FILE = ROOT / "config.yaml"
# Where the Frictionless job-tracker keeps its data (relative to this project).
TRACKER_DATA_FILE = ROOT / ".ui" / "storage" / "job-tracker" / "data" / "data.json"
SEEN_FILE = DATA_DIR / "seen_jobs.json"
DIGEST_FILE = DATA_DIR / "digest.html"


def load_config() -> dict:
    with open(CONFIG_FILE, "r", encoding="utf-8") as fh:
        cfg = yaml.safe_load(fh) or {}
    cfg.setdefault("keywords", [])
    cfg.setdefault("locations", [])
    cfg.setdefault("posted_within_hours", 24)
    cfg.setdefault("sources", {"linkedin": True})
    cfg.setdefault("max_pages", 3)
    cfg.setdefault("request_delay_seconds", 2.0)
    cfg.setdefault("title_blocklist", [])
    cfg.setdefault("write_to_tracker", True)
    # Env override (used by the remote/Docker run, which is email-only and has no
    # local job-tracker to feed): WRITE_TO_TRACKER=false disables the tracker write.
    env_wtt = os.getenv("WRITE_TO_TRACKER")
    if env_wtt is not None:
        cfg["write_to_tracker"] = env_wtt.strip().lower() not in ("0", "false", "no", "off", "")
    return cfg


def load_email_config() -> dict | None:
    """Return SMTP settings from .env, or None if not fully configured."""
    load_dotenv(ROOT / ".env")
    required = ["SMTP_HOST", "SMTP_PORT", "SMTP_USER", "SMTP_PASS", "EMAIL_FROM", "EMAIL_TO"]
    values = {k: os.getenv(k, "").strip() for k in required}
    # Treat the placeholder template values as "not configured".
    if not all(values.values()):
        return None
    low_pass = values["SMTP_PASS"].lower()
    placeholder_markers = ("paste", "your16char", "app_password", "xxxx", "16char")
    if any(m in low_pass for m in placeholder_markers):
        return None
    if values["SMTP_USER"].lower().startswith("your."):
        return None
    values["SMTP_PORT"] = int(values["SMTP_PORT"])
    return values
