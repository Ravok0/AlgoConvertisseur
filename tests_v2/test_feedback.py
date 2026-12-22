from types import SimpleNamespace

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from v2_backend.database import Base, get_db
from v2_backend.main import app


def feedback_client(tmp_path):
    engine = create_engine(
        f"sqlite:///{tmp_path / 'feedback.db'}",
        connect_args={"check_same_thread": False},
    )
    Base.metadata.create_all(engine)
    sessions = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

    def override_db():
        db = sessions()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_db
    return TestClient(app), sessions, engine


def cleanup(engine):
    app.dependency_overrides.clear()
    engine.dispose()


def test_feedback_saves_message_and_sends_validated_mail(tmp_path, monkeypatch):
    sent = {}
    monkeypatch.setattr("v2_backend.main.get_settings", lambda: SimpleNamespace(email_from="contact@example.com"))
    monkeypatch.setattr(
        "v2_backend.main.send_auth_email",
        lambda recipient, subject, text_body, html_body=None: sent.update(
            recipient=recipient, subject=subject, text=text_body, html=html_body
        ),
    )
    client, sessions, engine = feedback_client(tmp_path)
    try:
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
        assert response.json()["email_sent"] is True
        assert sent["recipient"] == "contact@example.com"
        assert "student@example.com" in sent["text"]
        assert "Algorithme Exemple" in sent["text"]
        assert "Erreur de traduction" in sent["subject"]
        with sessions() as db:
            from v2_backend.models import FeedbackMessage
            saved = db.query(FeedbackMessage).one()
            assert saved.reason == "bug"
            assert saved.subject == "Erreur de traduction"
            assert saved.status == "new"
            assert saved.algorithm == "Algorithme Exemple"
    finally:
        cleanup(engine)


def test_feedback_is_kept_even_if_mail_notification_fails(tmp_path, monkeypatch):
    monkeypatch.setattr("v2_backend.main.get_settings", lambda: SimpleNamespace(email_from="contact@example.com"))
    def fail_mail(*args, **kwargs):
        raise RuntimeError("mail unavailable")
    monkeypatch.setattr("v2_backend.main.send_auth_email", fail_mail)
    client, sessions, engine = feedback_client(tmp_path)
    try:
        response = client.post(
            "/api/feedback",
            json={"reason": "idea", "message": "Ajouter une nouvelle fonctionnalité."},
        )
        assert response.status_code == 200
        assert response.json()["ok"] is True
        assert response.json()["email_sent"] is False
        with sessions() as db:
            from v2_backend.models import FeedbackMessage
            assert db.query(FeedbackMessage).count() == 1
    finally:
        cleanup(engine)


def test_feedback_rejects_invalid_category_and_email(tmp_path, monkeypatch):
    monkeypatch.setattr("v2_backend.main.get_settings", lambda: SimpleNamespace(email_from="contact@example.com"))
    client, _, engine = feedback_client(tmp_path)
    try:
        base = {"reason": "bug", "message": "Un message suffisamment long."}
        bad_category = client.post("/api/feedback", json={**base, "reason": "admin"})
        bad_email = client.post("/api/feedback", json={**base, "email": "pas-une-adresse"})
        assert bad_category.status_code == 422
        assert bad_email.status_code == 422
    finally:
        cleanup(engine)
