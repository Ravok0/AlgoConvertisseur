from types import SimpleNamespace

from fastapi.testclient import TestClient

from v2_backend.main import app


def test_feedback_sends_validated_message_to_site_mailbox(monkeypatch):
    sent = {}
    monkeypatch.setattr("v2_backend.main.get_settings", lambda: SimpleNamespace(email_from="contact@example.com"))
    monkeypatch.setattr(
        "v2_backend.main.send_auth_email",
        lambda recipient, subject, text_body, html_body=None: sent.update(
            recipient=recipient, subject=subject, text=text_body, html=html_body
        ),
    )
    client = TestClient(app)
    response = client.post(
        "/api/feedback",
        json={
            "reason": "bug",
            "subject": "Erreur de traduction",
            "message": "La traduction ne fonctionne pas.",
            "email": "student@example.com",
            "algorithm": "Algorithme Exemple",
        },
    )
    assert response.status_code == 200
    assert response.json()["ok"] is True
    assert sent["recipient"] == "contact@example.com"
    assert "student@example.com" in sent["text"]
    assert "Algorithme Exemple" in sent["text"]
    assert "Erreur de traduction" in sent["subject"]


def test_feedback_rejects_invalid_category_and_email(monkeypatch):
    monkeypatch.setattr("v2_backend.main.get_settings", lambda: SimpleNamespace(email_from="contact@example.com"))
    client = TestClient(app)
    base = {"reason": "bug", "message": "Un message suffisamment long."}
    bad_category = client.post("/api/feedback", json={**base, "reason": "admin"})
    bad_email = client.post("/api/feedback", json={**base, "email": "pas-une-adresse"})
    assert bad_category.status_code == 422
    assert bad_email.status_code == 422
