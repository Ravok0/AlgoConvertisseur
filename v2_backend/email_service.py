"""Brevo transactional email sender for AlgoConvertisseur V2."""
import httpx

from .config import get_settings


BREVO_EMAIL_URL = "https://api.brevo.com/v3/smtp/email"


def send_auth_email(recipient: str, subject: str, text_body: str, html_body: str | None = None) -> None:
    settings = get_settings()
    if not settings.brevo_api_key or not settings.email_from:
        raise RuntimeError("Configure ALGO_BREVO_API_KEY et ALGO_EMAIL_FROM.")
    payload = {
        "sender": {
            "name": settings.email_from_name,
            "email": settings.email_from,
        },
        "to": [{"email": recipient}],
        "subject": subject,
        "textContent": text_body,
    }
    if html_body:
        payload["htmlContent"] = html_body
    response = httpx.post(
        BREVO_EMAIL_URL,
        headers={
            "accept": "application/json",
            "api-key": settings.brevo_api_key.get_secret_value(),
            "content-type": "application/json",
        },
        json=payload,
        timeout=15.0,
    )
    response.raise_for_status()
