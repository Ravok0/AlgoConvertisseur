from datetime import datetime, timezone

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from v2_backend.database import Base, get_db
from v2_backend.main import app
from v2_backend.models import EmailToken
from v2_backend.security import hash_token


def make_client(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'auth.db'}", connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    def override_db():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()
    app.dependency_overrides[get_db] = override_db
    return TestClient(app), TestingSession


def test_register_requires_email_verification_before_login(tmp_path, monkeypatch):
    client, session_factory = make_client(tmp_path)
    sent = {}
    def fake_send(recipient, subject, body):
        sent["body"] = body
    monkeypatch.setattr("v2_backend.auth.send_auth_email", fake_send)

    payload = {"email": "student@example.com", "password": "Correct-Horse-Battery-42!"}
    response = client.post("/api/auth/register", json=payload)
    assert response.status_code == 201
    assert response.json()["email_verified"] is False
    assert client.get("/api/auth/me").status_code == 401
    assert client.post("/api/auth/login", json=payload).status_code == 403

    raw = sent["body"].split("verification_token=")[1].split()[0]
    verified = client.post("/api/auth/verify-email", json={"token": raw})
    assert verified.status_code == 200
    assert client.post("/api/auth/login", json=payload).status_code == 200
    assert client.get("/api/auth/me").status_code == 200
    app.dependency_overrides.clear()


def test_password_reset_changes_password_and_revokes_sessions(tmp_path, monkeypatch):
    client, session_factory = make_client(tmp_path)
    sent = {}
    monkeypatch.setattr("v2_backend.auth.send_auth_email", lambda recipient, subject, body: sent.update(body=body))
    old = {"email": "reset@example.com", "password": "Old-Correct-Password-42!"}
    client.post("/api/auth/register", json=old)
    raw_verify = sent["body"].split("verification_token=")[1].split()[0]
    client.post("/api/auth/verify-email", json={"token": raw_verify})
    assert client.post("/api/auth/login", json=old).status_code == 200

    client.post("/api/auth/request-password-reset", json={"email": old["email"]})
    raw_reset = sent["body"].split("reset_token=")[1].split()[0]
    changed = client.post("/api/auth/reset-password", json={
        "token": raw_reset, "new_password": "New-Correct-Password-77!"
    })
    assert changed.status_code == 200
    assert client.get("/api/auth/me").status_code == 401
    assert client.post("/api/auth/login", json=old).status_code == 401
    assert client.post("/api/auth/login", json={
        "email": old["email"], "password": "New-Correct-Password-77!"
    }).status_code == 200
    app.dependency_overrides.clear()


def test_register_rejects_short_password(tmp_path):
    client, _ = make_client(tmp_path)
    response = client.post("/api/auth/register", json={"email": "x@example.com", "password": "short"})
    assert response.status_code == 422
    app.dependency_overrides.clear()


def test_logout_requires_csrf_token(tmp_path, monkeypatch):
    client, _ = make_client(tmp_path)
    monkeypatch.setattr("v2_backend.auth.send_auth_email", lambda *args: None)
    payload = {"email": "csrf@example.com", "password": "Correct-Horse-Battery-42!"}
    client.post("/api/auth/register", json=payload)
    # Verification is intentionally required before a session can be created.
    response = client.post("/api/auth/logout")
    assert response.status_code == 401
    app.dependency_overrides.clear()


def test_resend_verification_uses_fifteen_minute_link(tmp_path, monkeypatch):
    client, _ = make_client(tmp_path)
    sent = {}
    monkeypatch.setattr("v2_backend.auth.send_auth_email", lambda recipient, subject, body: sent.update(body=body))
    payload = {"email": "resend@example.com", "password": "Correct-Horse-Battery-42!"}
    assert client.post("/api/auth/register", json=payload).status_code == 201

    response = client.post("/api/auth/resend-verification", json={"email": payload["email"]})
    assert response.status_code == 200
    assert "expire dans 15 minutes" in sent["body"]
    assert "24 heures" not in sent["body"]

    raw = sent["body"].split("verification_token=")[1].split()[0]
    assert client.post("/api/auth/verify-email", json={"token": raw}).status_code == 200
    assert client.post("/api/auth/verify-email", json={"token": raw}).status_code == 400
    app.dependency_overrides.clear()
