"""Brevo transactional email sender for AlgoConvertisseur V2."""
import httpx2 as httpx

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
    headers = {
        "accept": "application/json",
        "api-key": settings.brevo_api_key.get_secret_value(),
        "content-type": "application/json",
        "accept-encoding": "identity",
    }
    # Use raw streaming and never let HTTPX automatically decompress an upstream body.
    with httpx.Client(timeout=15.0) as client:
        with client.stream("POST", BREVO_EMAIL_URL, headers=headers, json=payload) as response:
            response.raise_for_status()
            content_encoding = response.headers.get("content-encoding", "identity").strip().lower()
            if content_encoding not in {"", "identity"}:
                raise RuntimeError("Compressed email-provider responses are not accepted.")
            total = 0
            for chunk in response.iter_raw():
                total += len(chunk)
                if total > 256 * 1024:
                    raise RuntimeError("Email-provider response exceeds the allowed size.")
