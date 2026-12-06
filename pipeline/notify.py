"""Email notifications via SMTP (stdlib smtplib - no extra dependencies).

Design rules:
- Credentials come from environment variables only:
  PIPELINE_SMTP_USER and PIPELINE_SMTP_PASSWORD. Never from config files.
- When email is disabled in config, every send becomes a clearly logged
  "would have emailed" line, so local runs and tests behave identically
  to production runs except for the actual delivery.
- A failure to send email must never crash the pipeline itself; it is
  logged as an error and the run continues.
"""

from __future__ import annotations

import logging
import os
import smtplib
from email.message import EmailMessage
from pathlib import Path

from .config import EmailSettings

log = logging.getLogger("pipeline")


def _send(settings: EmailSettings, subject: str, body: str,
          attachment: Path | None = None) -> bool:
    if not settings.enabled:
        log.info("EMAIL (disabled, would have sent) | %s | to %s", subject, settings.recipients)
        return False
    user = os.environ.get("PIPELINE_SMTP_USER", "")
    password = os.environ.get("PIPELINE_SMTP_PASSWORD", "")
    if not user or not password:
        log.error("EMAIL FAILED | %s | PIPELINE_SMTP_USER / PIPELINE_SMTP_PASSWORD not set", subject)
        return False
    msg = EmailMessage()
    msg["From"] = settings.from_address
    msg["To"] = ", ".join(settings.recipients)
    msg["Subject"] = subject
    msg.set_content(body)
    if attachment and attachment.exists():
        msg.add_attachment(attachment.read_bytes(),
                           maintype="text", subtype="plain",
                           filename=attachment.name)
    try:
        with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=30) as smtp:
            if settings.use_tls:
                smtp.starttls()
            smtp.login(user, password)
            smtp.send_message(msg)
        log.info("EMAIL SENT | %s | to %s", subject, settings.recipients)
        return True
    except Exception as exc:  # email problems must not kill the run
        log.error("EMAIL FAILED | %s | %s", subject, exc)
        return False


def send_run_summary(settings: EmailSettings, summary_text: str) -> bool:
    if not settings.send_summary_on_success:
        return False
    return _send(settings, "Data pipeline - run summary", summary_text)


def send_failure_alert(settings: EmailSettings, subject_context: str,
                       detail: str, log_file: Path | None = None) -> bool:
    if not settings.alert_on_failure:
        return False
    body = (f"The automated data pipeline hit a failure.\n\n"
            f"{subject_context}\n\n{detail}\n\n"
            f"The run log is attached for diagnosis.")
    return _send(settings, f"ALERT: data pipeline failure - {subject_context}",
                 body, attachment=log_file)
