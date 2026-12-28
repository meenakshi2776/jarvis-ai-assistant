import logging
import smtplib
from email.message import EmailMessage

import httpx

from ..config import get_settings

log = logging.getLogger("jarvis.email")


def send_email(to: str, subject: str, text: str) -> bool:
    """Send a plain-text email. Returns False when delivery failed or is not configured."""
    s = get_settings()
    if not s.email_enabled:
        if s.environment == "development":
            # Lets a developer follow verification and reset links without a mail account.
            log.warning("Email is not configured. Message for %s:\n%s", to, text)
        return False
    try:
        if s.email_provider == "resend":
            httpx.post(
                "https://api.resend.com/emails",
                headers={"Authorization": f"Bearer {s.resend_api_key}"},
                json={"from": s.email_from, "to": [to], "subject": subject, "text": text},
                timeout=15,
            ).raise_for_status()
        else:
            message = EmailMessage()
            message["From"], message["To"], message["Subject"] = s.email_from, to, subject
            message.set_content(text)
            with smtplib.SMTP(s.smtp_host, s.smtp_port, timeout=15) as smtp:
                smtp.starttls()
                if s.smtp_username:
                    smtp.login(s.smtp_username, s.smtp_password)
                smtp.send_message(message)
        return True
    except (httpx.HTTPError, smtplib.SMTPException, OSError) as exc:
        log.error("Email delivery failed: %s", type(exc).__name__)
        return False
