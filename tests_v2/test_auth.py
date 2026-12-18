from datetime import datetime, timezone

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from v2_backend.database import Base, get_db
from v2_backend.main import app
from v2_backend.models import User


def make_client(tmp_path):
    engine = create_engine(
        f"sqlite:///{tmp_path / 'auth.db'}",
        connect_args={"check_same_thread": False},
    )
    Base.metadata.create_all(engine)
    testing_session = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

    def override_db():
        db = testing_session()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_db
    return TestClient(app), testing_session


def mock_firebase(monkeypatch, *, uid="firebase-user-1", email="student@example.com", verified=True, name="Student"):
    claims = {
        "uid": uid,
        "sub": uid,
        "email": email,
        "email_verified": verified,
        "name": name,
    }
    monkeypatch.setattr("v2_backend.auth.verify_firebase_id_token", lambda token: claims)
    return claims


def test_sync_creates_user_and_never_accepts_client_role(tmp_path, monkeypatch):
    client, sessions = make_client(tmp_path)
    mock_firebase(monkeypatch)
    response = client.post(
        "/api/auth/sync",
        headers={"Authorization": "Bearer valid-firebase-token"},
        json={"role": "admin", "firebase_uid": "attacker-uid"},
    )
    assert response.status_code == 200
    assert response.json()["role"] == "user"
    with sessions() as db:
        user = db.query(User).one()
        assert user.firebase_uid == "firebase-user-1"
        assert user.email == "student@example.com"
    app.dependency_overrides.clear()


def test_sync_allows_unverified_account_but_me_requires_verified_email(tmp_path, monkeypatch):
    client, _ = make_client(tmp_path)
    mock_firebase(monkeypatch, verified=False)
    headers = {"Authorization": "Bearer valid-firebase-token"}
    synced = client.post("/api/auth/sync", headers=headers)
    assert synced.status_code == 200
    assert synced.json()["email_verified"] is False
    assert client.get("/api/auth/me", headers=headers).status_code == 403
    app.dependency_overrides.clear()


def test_me_returns_sql_role_for_verified_firebase_user(tmp_path, monkeypatch):
    client, sessions = make_client(tmp_path)
    mock_firebase(monkeypatch)
    with sessions() as db:
        db.add(User(
            firebase_uid="firebase-user-1",
            email="student@example.com",
            role="admin",
            email_verified_at=datetime.now(timezone.utc),
        ))
        db.commit()
    response = client.get(
        "/api/auth/me",
        headers={"Authorization": "Bearer valid-firebase-token"},
    )
    assert response.status_code == 200
    assert response.json()["role"] == "admin"
    app.dependency_overrides.clear()


def test_me_rejects_missing_or_invalid_bearer_token(tmp_path, monkeypatch):
    client, _ = make_client(tmp_path)
    assert client.get("/api/auth/me").status_code == 401
    monkeypatch.setattr(
        "v2_backend.auth.verify_firebase_id_token",
        lambda token: (_ for _ in ()).throw(ValueError("invalid token")),
    )
    assert client.get(
        "/api/auth/me",
        headers={"Authorization": "Bearer invalid"},
    ).status_code == 401
    app.dependency_overrides.clear()


def test_sync_refuses_to_link_existing_email_without_verification(tmp_path, monkeypatch):
    client, sessions = make_client(tmp_path)
    with sessions() as db:
        db.add(User(email="student@example.com", role="user"))
        db.commit()
    mock_firebase(monkeypatch, verified=False)
    response = client.post(
        "/api/auth/sync",
        headers={"Authorization": "Bearer valid-firebase-token"},
    )
    assert response.status_code == 409
    app.dependency_overrides.clear()


def test_verification_email_uses_firebase_action_link(tmp_path, monkeypatch):
    client, _ = make_client(tmp_path)
    mock_firebase(monkeypatch, verified=False)
    sent = {}
    monkeypatch.setattr(
        "v2_backend.auth.create_email_verification_link",
        lambda email, continue_url: "https://firebase.example/verify",
    )
    monkeypatch.setattr(
        "v2_backend.auth.send_auth_email",
        lambda recipient, subject, body: sent.update(recipient=recipient, body=body),
    )
    response = client.post(
        "/api/auth/send-verification",
        headers={"Authorization": "Bearer valid-firebase-token"},
    )
    assert response.status_code == 200
    assert sent["recipient"] == "student@example.com"
    assert "https://firebase.example/verify" in sent["body"]
    app.dependency_overrides.clear()


def test_password_reset_response_does_not_reveal_account_existence(tmp_path, monkeypatch):
    client, _ = make_client(tmp_path)
    monkeypatch.setattr(
        "v2_backend.auth.firebase_auth.get_user_by_email",
        lambda email, app: (_ for _ in ()).throw(RuntimeError("not found")),
    )
    monkeypatch.setattr("v2_backend.auth.get_firebase_app", lambda: object())
    response = client.post(
        "/api/auth/request-password-reset",
        json={"email": "unknown@example.com"},
    )
    assert response.status_code == 200
    assert "Si un compte existe" in response.json()["message"]
    app.dependency_overrides.clear()


def test_profile_update_requires_verified_user_and_saves_display_name(tmp_path, monkeypatch):
    client, sessions = make_client(tmp_path)
    mock_firebase(monkeypatch, name="Old Name")
    headers = {"Authorization": "Bearer valid-firebase-token"}
    synced = client.post("/api/auth/sync", headers=headers)
    assert synced.status_code == 200

    response = client.put("/api/auth/profile", headers=headers, json={"display_name": "New Name"})
    assert response.status_code == 200
    assert response.json()["display_name"] == "New Name"
    with sessions() as db:
        assert db.query(User).one().display_name == "New Name"
    app.dependency_overrides.clear()


def test_profile_update_rejects_short_name(tmp_path, monkeypatch):
    client, _ = make_client(tmp_path)
    mock_firebase(monkeypatch)
    headers = {"Authorization": "Bearer valid-firebase-token"}
    client.post("/api/auth/sync", headers=headers)
    response = client.put("/api/auth/profile", headers=headers, json={"display_name": "A"})
    assert response.status_code == 422
    app.dependency_overrides.clear()
