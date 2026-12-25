from datetime import datetime, timezone

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from v2_backend.database import Base, get_db
from v2_backend.main import app
from v2_backend.models import EmailToken, User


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
        assert user.verification_required is True
    app.dependency_overrides.clear()


def test_sync_requires_code_for_new_google_account_even_when_firebase_email_is_verified(tmp_path, monkeypatch):
    client, sessions = make_client(tmp_path)
    mock_firebase(monkeypatch, verified=True)
    sent = {}
    monkeypatch.setattr("v2_backend.auth.secrets.randbelow", lambda limit: 654321)
    monkeypatch.setattr("v2_backend.auth.send_auth_email", lambda recipient, subject, body, html_body=None: sent.update(recipient=recipient, body=body))
    monkeypatch.setattr("v2_backend.auth.get_firebase_app", lambda: object())
    monkeypatch.setattr("v2_backend.auth.firebase_auth.update_user", lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("Google email is already verified")))
    headers = {"Authorization": "Bearer valid-firebase-token"}

    synced = client.post("/api/auth/sync", headers=headers)
    assert synced.status_code == 200
    assert synced.json()["verification_required"] is True
    assert client.get("/api/auth/me", headers=headers).status_code == 403

    sent_response = client.post("/api/auth/send-verification", headers=headers)
    assert sent_response.status_code == 200
    assert "654321" in sent["body"]
    verified = client.post("/api/auth/verify-email-code", headers=headers, json={"code": "654321"})
    assert verified.status_code == 200
    assert client.get("/api/auth/me", headers=headers).status_code == 200
    with sessions() as db:
        user = db.query(User).one()
        assert user.verification_required is False
        assert user.email_verified_at is not None
    app.dependency_overrides.clear()


def test_public_translation_blocks_new_google_account_until_code_verified(tmp_path, monkeypatch):
    client, _ = make_client(tmp_path)
    mock_firebase(monkeypatch, verified=True)
    headers = {"Authorization": "Bearer valid-firebase-token"}
    synced = client.post("/api/auth/sync", headers=headers)
    assert synced.status_code == 200
    assert synced.json()["verification_required"] is True
    response = client.post("/api/translate", headers=headers, json={"algorithm": "Algorithme Test\nDébut\nFin"})
    assert response.status_code == 403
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
    monkeypatch.setattr("v2_backend.auth.settings.admin_email", "student@example.com")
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


def test_verification_email_sends_six_digit_code_and_verifies_account(tmp_path, monkeypatch):
    client, sessions = make_client(tmp_path)
    mock_firebase(monkeypatch, verified=False)
    sent = {}
    generated_codes = iter([123456, 123457])
    monkeypatch.setattr("v2_backend.auth.secrets.randbelow", lambda limit: next(generated_codes))
    monkeypatch.setattr(
        "v2_backend.auth.send_auth_email",
        lambda recipient, subject, body, html_body=None: sent.update(
            recipient=recipient, subject=subject, body=body, html=html_body
        ),
    )
    monkeypatch.setattr(
        "v2_backend.auth.get_firebase_app",
        lambda: object(),
    )
    updated = {}
    monkeypatch.setattr(
        "v2_backend.auth.firebase_auth.update_user",
        lambda uid, app, **kwargs: updated.update(uid=uid, **kwargs),
    )
    headers = {"Authorization": "Bearer valid-firebase-token"}
    sent_response = client.post("/api/auth/send-verification", headers=headers)
    assert sent_response.status_code == 200
    assert "6 chiffres" in sent_response.json()["message"]
    assert sent["recipient"] == "student@example.com"
    assert "123456" in sent["body"]
    assert "123456" in sent["html"]
    assert "Firebase" not in sent["subject"]

    invalid = client.post("/api/auth/verify-email-code", headers=headers, json={"code": "000000"})
    assert invalid.status_code == 400

    # A wrong attempt burns the old code, so issue a fresh one.
    client.post("/api/auth/resend-verification", headers=headers)
    verified = client.post("/api/auth/verify-email-code", headers=headers, json={"code": "123457"})
    assert verified.status_code == 200
    assert verified.json()["verified"] is True
    assert updated == {"uid": "firebase-user-1", "email_verified": True}
    with sessions() as db:
        assert db.query(EmailToken).filter_by(purpose="verification", consumed_at=None).count() == 0
        assert db.query(User).one().email_verified_at is not None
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
    with sessions() as db:
        db.add(User(email="student@example.com", role="user"))
        db.commit()
    mock_firebase(monkeypatch, name="Old Name")
    headers = {"Authorization": "Bearer valid-firebase-token"}
    synced = client.post("/api/auth/sync", headers=headers)
    assert synced.status_code == 200
    assert synced.json()["verification_required"] is False

    response = client.put("/api/auth/profile", headers=headers, json={"display_name": "New Name"})
    assert response.status_code == 200
    assert response.json()["display_name"] == "New Name"
    with sessions() as db:
        assert db.query(User).one().display_name == "New Name"
    app.dependency_overrides.clear()


def test_profile_update_rejects_short_name(tmp_path, monkeypatch):
    client, sessions = make_client(tmp_path)
    with sessions() as db:
        db.add(User(email="student@example.com", role="user"))
        db.commit()
    mock_firebase(monkeypatch)
    headers = {"Authorization": "Bearer valid-firebase-token"}
    client.post("/api/auth/sync", headers=headers)
    response = client.put("/api/auth/profile", headers=headers, json={"display_name": "A"})
    assert response.status_code == 422
    app.dependency_overrides.clear()


def test_saved_examples_are_private_and_can_be_deleted(tmp_path, monkeypatch):
    client, sessions = make_client(tmp_path)
    with sessions() as db:
        db.add(User(email="student@example.com", role="user"))
        db.commit()
    mock_firebase(monkeypatch)
    headers = {"Authorization": "Bearer valid-firebase-token"}
    synced = client.post("/api/auth/sync", headers=headers)
    assert synced.status_code == 200

    created = client.post(
        "/api/auth/examples",
        headers=headers,
        json={"title": "Boucle Pour", "algorithm": "Pour i de 1 à 5\n  Ecrire(i)\nFinPour"},
    )
    assert created.status_code == 200
    item = created.json()
    assert item["title"] == "Boucle Pour"
    assert "Ecrire(i)" in item["algorithm"]

    listed = client.get("/api/auth/examples", headers=headers)
    assert listed.status_code == 200
    assert len(listed.json()["examples"]) == 1
    assert listed.json()["examples"][0]["id"] == item["id"]

    deleted = client.delete(f"/api/auth/examples/{item['id']}", headers=headers)
    assert deleted.status_code == 200
    assert deleted.json()["deleted"] is True
    assert client.get("/api/auth/examples", headers=headers).json()["examples"] == []
    app.dependency_overrides.clear()


def test_saved_examples_cannot_be_deleted_by_another_user(tmp_path, monkeypatch):
    client, sessions = make_client(tmp_path)
    with sessions() as db:
        db.add_all([User(email="owner@example.com", role="user"), User(email="other@example.com", role="user")])
        db.commit()
    mock_firebase(monkeypatch, uid="owner-1", email="owner@example.com")
    headers = {"Authorization": "Bearer valid-firebase-token"}
    client.post("/api/auth/sync", headers=headers)
    created = client.post(
        "/api/auth/examples",
        headers=headers,
        json={"title": "Privé", "algorithm": "Début\nFin"},
    )
    example_id = created.json()["id"]

    mock_firebase(monkeypatch, uid="other-2", email="other@example.com")
    forbidden = client.delete(f"/api/auth/examples/{example_id}", headers=headers)
    assert forbidden.status_code == 404
    app.dependency_overrides.clear()


def test_admin_role_is_revoked_when_firebase_email_changes_away_from_owner(tmp_path, monkeypatch):
    client, sessions = make_client(tmp_path)
    monkeypatch.setattr("v2_backend.auth.settings.admin_email", "owner@example.com")
    with sessions() as db:
        db.add(User(
            firebase_uid="owner-firebase-uid",
            email="owner@example.com",
            role="admin",
            email_verified_at=datetime.now(timezone.utc),
        ))
        db.commit()

    mock_firebase(
        monkeypatch,
        uid="owner-firebase-uid",
        email="new-address@example.com",
        verified=True,
    )
    response = client.post(
        "/api/auth/sync",
        headers={"Authorization": "Bearer valid-firebase-token"},
    )
    assert response.status_code == 200
    assert response.json()["role"] == "user"
    with sessions() as db:
        assert db.query(User).one().role == "user"
    app.dependency_overrides.clear()



def test_password_reset_delivery_failure_is_logged_without_revealing_account(tmp_path, monkeypatch, caplog):
    client, _ = make_client(tmp_path)
    account = type("FirebaseAccount", (), {"disabled": False, "email_verified": True})()
    monkeypatch.setattr(
        "v2_backend.auth.firebase_auth.get_user_by_email",
        lambda email, app: account,
    )
    monkeypatch.setattr("v2_backend.auth.get_firebase_app", lambda: object())
    monkeypatch.setattr(
        "v2_backend.auth.create_password_reset_link",
        lambda email, continue_url: "https://example.firebaseapp.com/action?mode=resetPassword&oobCode=sample&apiKey=sample",
    )
    monkeypatch.setattr(
        "v2_backend.auth.settings.public_base_url",
        "https://algoconvertisseur-interface-v3.onrender.com",
    )

    def fail_delivery(*args, **kwargs):
        raise RuntimeError("simulated email provider outage")

    monkeypatch.setattr("v2_backend.auth.send_auth_email", fail_delivery)
    response = client.post(
        "/api/auth/request-password-reset",
        json={"email": "student@example.com"},
    )

    assert response.status_code == 200
    assert "Si un compte existe" in response.json()["message"]
    assert "Password reset email delivery failed" in caplog.text
    assert "simulated email provider outage" not in response.json()["message"]
    app.dependency_overrides.clear()
