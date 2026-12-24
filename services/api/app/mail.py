import logging
import smtplib
import ssl
from email.message import EmailMessage

from app.config import settings

log = logging.getLogger("urbanclime.mail")


def link(page: str, token: str) -> str:
    """The token goes after '#', which browsers never send to servers, so it stays out of access logs."""
    return f"{settings.web_origin}/{page}#token={token}"


def send_mail(to: str, subject: str, body: str) -> None:
    """Runs after the response. Failures are logged; every mail can be requested again from the app."""
    message = EmailMessage()
    message["From"], message["To"], message["Subject"] = settings.mail_from, to, subject
    message.set_content(body)
    try:
        with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=10) as smtp:
            if settings.smtp_starttls:
                smtp.starttls(context=ssl.create_default_context())
            if settings.smtp_user:
                smtp.login(settings.smtp_user, settings.smtp_password)
            smtp.send_message(message)
    except (smtplib.SMTPException, OSError):
        log.exception("mail not sent subject=%r", subject)
