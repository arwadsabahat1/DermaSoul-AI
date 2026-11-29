"""Local browser fixture: no production app lifespan, SMTP or public-table writes."""
import sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend")); sys.path.insert(0, str(ROOT / "tests"))
from support.isolated_environment import IsolatedEnvironment
from unittest import mock
from fastapi import Header, HTTPException
from app.config import settings
from app.services import email_verification_service
import uvicorn
environment = IsolatedEnvironment(processing_seconds=3)
verification_mailbox = {}


def capture_verification(email, link):
    verification_mailbox[email] = link
    return True


@environment.app.get("/test/verification-link")
def verification_link(email: str, x_verification_key: str = Header("")):
    if x_verification_key != "isolated-browser-controls":
        raise HTTPException(403)
    return {"link": verification_mailbox.get(email)}


# Email exists only in the fixture's memory. No SMTP calls or live-account writes.
settings.SMTP_ENABLED = True
try:
    environment.start_worker()
    with mock.patch.object(email_verification_service, "send_email_verification", side_effect=capture_verification), \
            mock.patch("app.services.notification_service.send_email", return_value=True):
        uvicorn.run(environment.app, host="127.0.0.1", port=8011, log_level="warning")
finally:
    environment.close()
