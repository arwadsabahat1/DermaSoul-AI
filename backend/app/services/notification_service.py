import smtplib
import logging
from email.message import EmailMessage

from app.config import settings

logger = logging.getLogger("dermasoul.notifications")


def send_email(subject: str, body: str, recipient_email: str) -> bool:
    if not settings.SMTP_ENABLED:
        return False

    if not recipient_email:
        return False

    message = EmailMessage()
    message["Subject"] = subject
    message["From"] = settings.SMTP_FROM_EMAIL
    message["To"] = recipient_email
    message.set_content(body)

    try:
        with smtplib.SMTP(settings.SMTP_HOST, settings.SMTP_PORT, timeout=15) as server:
            if settings.SMTP_USE_TLS:
                server.starttls()

            if settings.SMTP_USERNAME and settings.SMTP_PASSWORD:
                server.login(settings.SMTP_USERNAME, settings.SMTP_PASSWORD)

            server.send_message(message)
        return True
    except Exception:
        # Intentionally swallow errors so diagnosis flow never fails due to email.
        return False


def send_high_risk_alert_email(
    recipient_email: str,
    consultation_id: str,
    predicted_disease: str,
    risk_level: str,
) -> bool:
    subject = "Your DermaSoul assessment is ready"
    body = (
        "An update to your DermaSoul assessment is available.\n\n"
        f"Sign in to read your results and guidance: {settings.FRONTEND_BASE_URL}/app/consultations/{consultation_id}\n\n"
        "Your clinical results are available inside your account."
    )
    return send_email(subject=subject, body=body, recipient_email=recipient_email)


def send_password_reset_email(recipient_email: str, reset_url: str) -> bool:
    delivered = send_email(
        subject="Reset your DermaSoul password",
        body=(
            "A password reset was requested for your DermaSoul account.\n\n"
            f"Choose a new password: {reset_url}\n\n"
            f"This link expires in {settings.PASSWORD_RESET_EXPIRE_MINUTES} minutes and works once.\n"
            "If you did not request this, you can ignore this email. Your password has not changed.\n"
        ),
        recipient_email=recipient_email,
    )
    if not delivered:
        # Never log the link, token, password, or recipient.
        logger.warning("A requested password-reset email could not be delivered.")
    return delivered


def send_email_verification(recipient_email: str, verification_url: str) -> bool:
    delivered = send_email(
        subject="Verify your DermaSoul email",
        body=(
            "Confirm the email address for your DermaSoul account.\n\n"
            f"Open this page and select Verify email: {verification_url}\n\n"
            f"This link expires in {settings.EMAIL_VERIFICATION_EXPIRE_HOURS} hours and works once.\n"
            "If you did not create an account or request verification, do not confirm it.\n"
            "This link does not sign you in or change your password.\n"
        ),
        recipient_email=recipient_email,
    )
    if not delivered:
        logger.warning("A requested email-verification message could not be delivered.")
    return delivered
