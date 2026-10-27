"""Send the digest via SMTP using settings from .env."""
from __future__ import annotations

import datetime as _dt
import os
import smtplib
import ssl
from email.message import EmailMessage

# ── HARD RULE ────────────────────────────────────────────────────────────────
# Never email these domains from a laptop/local run. This is the single choke
# point for every send (legacy AND per-profile), so a stray recipient — e.g. the
# old .env EMAIL_TO — can't leak out. The block is lifted ONLY when the trusted
# remote/CI runner explicitly sets ALLOW_OPTIMIZED_EMAIL=1, which the laptop
# never does. Do not remove without the user's say-so.
BLOCKED_DOMAINS = ("optimizedelectrotech.com",)


def is_blocked_recipient(addr: str | None) -> bool:
    if not addr:
        return False
    if os.getenv("ALLOW_OPTIMIZED_EMAIL", "").strip().lower() in ("1", "true", "yes", "on"):
        return False
    domain = addr.rsplit("@", 1)[-1].strip().lower()
    return any(domain == d or domain.endswith("." + d) for d in BLOCKED_DOMAINS)


def send(
    html_body: str,
    email_cfg: dict,
    job_count: int,
    to_addr: str | None = None,
    name: str | None = None,
) -> None:
    recipient = to_addr or email_cfg["EMAIL_TO"]
    # Last line of defense — refuse blocked domains even if a caller forgot to check.
    if is_blocked_recipient(recipient):
        raise RuntimeError(
            f"Refusing to email blocked domain ({recipient}) — HARD RULE: no mail to "
            f"{', '.join(BLOCKED_DOMAINS)} from local runs. Set ALLOW_OPTIMIZED_EMAIL=1 "
            f"only in the trusted remote runner to override."
        )
    today = _dt.date.today().strftime("%d %b %Y")
    msg = EmailMessage()
    subject_count = f"{job_count} new" if job_count else "no new"
    who = f" for {name}" if name else ""
    msg["Subject"] = f"Daily Jobs{who} ({subject_count}) — {today}"
    msg["From"] = email_cfg["EMAIL_FROM"]
    msg["To"] = recipient
    msg.set_content(
        "Your email client does not support HTML. Open the attached digest, "
        "or view the new jobs in the Job Tracker via /ui in Claude Code."
    )
    msg.add_alternative(html_body, subtype="html")

    context = ssl.create_default_context()
    with smtplib.SMTP(email_cfg["SMTP_HOST"], email_cfg["SMTP_PORT"], timeout=30) as server:
        server.ehlo()
        server.starttls(context=context)
        server.login(email_cfg["SMTP_USER"], email_cfg["SMTP_PASS"])
        server.send_message(msg)
