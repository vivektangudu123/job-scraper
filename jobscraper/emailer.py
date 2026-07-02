"""Send the digest via SMTP using settings from .env."""
from __future__ import annotations

import datetime as _dt
import smtplib
import ssl
from email.message import EmailMessage


def send(html_body: str, email_cfg: dict, job_count: int) -> None:
    today = _dt.date.today().strftime("%d %b %Y")
    msg = EmailMessage()
    subject_count = f"{job_count} new" if job_count else "no new"
    msg["Subject"] = f"Daily Jobs ({subject_count}) — {today}"
    msg["From"] = email_cfg["EMAIL_FROM"]
    msg["To"] = email_cfg["EMAIL_TO"]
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
