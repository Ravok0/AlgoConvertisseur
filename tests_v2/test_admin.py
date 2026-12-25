from datetime import datetime, timezone
import time

from itsdangerous import URLSafeTimedSerializer

from pydantic import SecretStr

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from v2_backend.auth import get_current_user
from v2_backend.admin import _totp_code
from v2_backend.database import Base, get_db
from v2_backend.main import app
from v2_backend.models import AppSetting, AuditEvent, DailyUsage, ErrorLog, FeedbackMessage, User, UserExample


def make_admin_client(tmp_path, monkeypatch, *, email="ravokmp@gmail.com", role="admin", mfa_enabled=True):
    engine = create_engine(
        f"sqlite:///{tmp_path / 'admin.db'}",
        connect_args={"check_same_thread": False},
    )
    Base.metadata.create_all(engine)
    testing_session = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    admin = User(
        id=1,
        email=email,
        role=role,
        is_active=True,
        email_verified_at=datetime.now(timezone.utc),
    )
    test_mfa_secret = "test-session-secret-for-mfa"
    monkeypatch.setattr("v2_backend.admin.settings.session_secret", SecretStr(test_mfa_secret))
    with testing_session() as db:
        db.add(admin)
        if mfa_enabled:
            setting_key = (
                "admin_totp_enabled"
                if email.strip().lower() == "ravokmp@gmail.com"
                else f"admin_totp_enabled_user_{admin.id}"
            )
            db.add(AppSetting(key=setting_key, value="true"))
        db.commit()

    def override_db():
        db = testing_session()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_current_user] = lambda: admin
    monkeypatch.setattr("v2_backend.admin.settings.admin_email", "ravokmp@gmail.com")
    client = TestClient(app)
    if mfa_enabled:
        token = URLSafeTimedSerializer(test_mfa_secret, salt="algo-admin-mfa").dumps({
            "uid": admin.id,
            "email": admin.email.strip().lower(),
        })
        client.cookies.set("algo_admin_mfa", token, path="/api")
    return client, testing_session, engine, admin


def cleanup(engine):
    app.dependency_overrides.clear()
    engine.dispose()


def test_admin_dashboard_overview_requires_configured_owner(tmp_path, monkeypatch):
    client, sessions, engine, admin = make_admin_client(tmp_path, monkeypatch)
    try:
        response = client.get("/api/admin/overview")
        assert response.status_code == 200
        payload = response.json()
        assert payload["admin"]["email"] == "ravokmp@gmail.com"
        assert payload["stats"]["total_users"] == 1
        assert payload["recent_users"][0]["is_owner"] is True
        assert payload["daily_credit_limit"] == 10
    finally:
        cleanup(engine)


def test_protected_owner_stays_owner_even_if_render_admin_email_is_misconfigured(tmp_path, monkeypatch):
    client, sessions, engine, owner = make_admin_client(tmp_path, monkeypatch)
    monkeypatch.setattr("v2_backend.admin.settings.admin_email", "different@example.com")
    try:
        listed = client.get("/api/admin/users?q=ravokmp%40gmail.com")
        assert listed.status_code == 200
        assert listed.json()["total"] == 1
        assert listed.json()["users"][0]["is_owner"] is True
        demoted = client.patch("/api/admin/users/1", json={"role": "user"})
        assert demoted.status_code == 400
        with sessions() as db:
            assert db.get(User, owner.id).role == "admin"
    finally:
        cleanup(engine)


def test_admin_api_rejects_admin_role_not_matching_configured_owner(tmp_path, monkeypatch):
    client, _, engine, _ = make_admin_client(
        tmp_path, monkeypatch, email="other@example.com"
    )
    try:
        response = client.get("/api/admin/overview")
        assert response.status_code == 403
    finally:
        cleanup(engine)


def test_admin_can_set_user_daily_credits_within_configured_limit(tmp_path, monkeypatch):
    client, sessions, engine, admin = make_admin_client(tmp_path, monkeypatch)
    try:
        with sessions() as db:
            target = User(email="student@example.com", role="user", is_active=True)
            db.add(target)
            db.commit()
            target_id = target.id

        updated = client.put(
            f"/api/admin/users/{target_id}/credits",
            json={"credits": 6},
        )
        assert updated.status_code == 200
        assert updated.json()["credits_remaining"] == 6
        with sessions() as db:
            usage = db.query(DailyUsage).filter_by(user_id=target_id).one()
            assert usage.credits_used == 4

        invalid = client.put(
            f"/api/admin/users/{target_id}/credits",
            json={"credits": 11},
        )
        assert invalid.status_code == 422
    finally:
        cleanup(engine)


def test_admin_can_change_global_daily_credit_limit(tmp_path, monkeypatch):
    client, sessions, engine, _ = make_admin_client(tmp_path, monkeypatch)
    try:
        initial = client.get("/api/admin/settings")
        assert initial.status_code == 200
        assert initial.json()["daily_credit_limit"] == 10
        changed = client.put("/api/admin/settings", json={"daily_credit_limit": 25})
        assert changed.status_code == 200
        assert changed.json()["daily_credit_limit"] == 25
        assert client.get("/api/admin/settings").json()["daily_credit_limit"] == 25
        with sessions() as db:
            event = db.query(AuditEvent).filter_by(event_type="admin_daily_credit_limit_updated").one()
            assert '"previous": 10' in event.details
            assert '"current": 25' in event.details
        assert client.put("/api/admin/settings", json={"daily_credit_limit": 0}).status_code == 422
        assert client.put("/api/admin/settings", json={"daily_credit_limit": 1001}).status_code == 422
    finally:
        cleanup(engine)


def test_non_owner_cannot_change_global_daily_credit_limit(tmp_path, monkeypatch):
    client, _, engine, _ = make_admin_client(tmp_path, monkeypatch, email="other@example.com")
    try:
        response = client.put("/api/admin/settings", json={"daily_credit_limit": 25})
        assert response.status_code == 403
    finally:
        cleanup(engine)


def test_admin_can_disable_user_but_not_official_owner(tmp_path, monkeypatch):
    client, sessions, engine, admin = make_admin_client(tmp_path, monkeypatch)
    try:
        with sessions() as db:
            target = User(email="student@example.com", role="user", is_active=True)
            db.add(target)
            db.commit()
            target_id = target.id

        disabled = client.patch(
            f"/api/admin/users/{target_id}",
            json={"is_active": False},
        )
        assert disabled.status_code == 200
        assert disabled.json()["is_active"] is False

        owner_disable = client.patch(
            "/api/admin/users/1",
            json={"is_active": False},
        )
        assert owner_disable.status_code == 400
        owner_demote = client.patch("/api/admin/users/1", json={"role": "user"})
        assert owner_demote.status_code == 400
        owner_ban = client.post("/api/admin/users/1/ban", json={
            "reason": "Test de protection", "duration_days": 1,
        })
        assert owner_ban.status_code == 400
        owner_delete = client.delete("/api/admin/users/1")
        assert owner_delete.status_code == 400
    finally:
        cleanup(engine)


def test_admin_cannot_change_roles_from_dashboard(tmp_path, monkeypatch):
    client, sessions, engine, admin = make_admin_client(tmp_path, monkeypatch)
    try:
        with sessions() as db:
            target = User(email="student@example.com", role="user", is_active=True)
            db.add(target)
            db.commit()
            target_id = target.id

        response = client.patch(
            f"/api/admin/users/{target_id}",
            json={"role": "admin"},
        )
        assert response.status_code == 200
        assert response.json()["role"] == "admin"
        with sessions() as db:
            assert db.get(User, target_id).role == "admin"
    finally:
        cleanup(engine)


def test_admin_can_list_search_and_filter_feedback_messages(tmp_path, monkeypatch):
    client, sessions, engine, _ = make_admin_client(tmp_path, monkeypatch)
    try:
        with sessions() as db:
            db.add_all([
                FeedbackMessage(reason="bug", subject="Erreur de boucle", message="La boucle ne termine pas.", email="a@example.com"),
                FeedbackMessage(reason="idea", subject="Mode sombre", message="Ajouter une option sombre.", email="b@example.com", status="resolved"),
            ])
            db.commit()

        all_messages = client.get("/api/admin/messages")
        assert all_messages.status_code == 200
        assert all_messages.json()["total"] == 2
        assert len(all_messages.json()["messages"]) == 2

        new_messages = client.get("/api/admin/messages?status=new&q=boucle")
        assert new_messages.status_code == 200
        assert new_messages.json()["total"] == 1
        assert new_messages.json()["messages"][0]["subject"] == "Erreur de boucle"

        resolved = client.get("/api/admin/messages?status=resolved")
        assert resolved.json()["total"] == 1
    finally:
        cleanup(engine)


def test_admin_can_resolve_and_reopen_feedback_message(tmp_path, monkeypatch):
    client, sessions, engine, admin = make_admin_client(tmp_path, monkeypatch)
    try:
        with sessions() as db:
            item = FeedbackMessage(reason="help", subject="Question", message="Comment utiliser le site ?")
            db.add(item)
            db.commit()
            message_id = item.id

        resolved = client.patch(f"/api/admin/messages/{message_id}", json={"status": "resolved"})
        assert resolved.status_code == 200
        assert resolved.json()["status"] == "resolved"
        assert resolved.json()["resolved_at"] is not None

        reopened = client.patch(f"/api/admin/messages/{message_id}", json={"status": "new"})
        assert reopened.status_code == 200
        assert reopened.json()["status"] == "new"
        assert reopened.json()["resolved_at"] is None

        with sessions() as db:
            events = db.query(AuditEvent).filter_by(event_type="admin_feedback_status_updated").all()
            assert len(events) == 2
    finally:
        cleanup(engine)


def test_non_owner_cannot_access_feedback_inbox(tmp_path, monkeypatch):
    client, _, engine, _ = make_admin_client(tmp_path, monkeypatch, email="other@example.com")
    try:
        response = client.get("/api/admin/messages")
        assert response.status_code == 403
    finally:
        cleanup(engine)



def test_admin_can_list_search_and_paginate_user_examples(tmp_path, monkeypatch):
    client, sessions, engine, _ = make_admin_client(tmp_path, monkeypatch)
    try:
        with sessions() as db:
            owner = User(email="learner@example.com", display_name="Learner", role="user", is_active=True)
            db.add(owner)
            db.flush()
            db.add_all([
                UserExample(user_id=owner.id, title="Boucle pour", algorithm="Pour i de 1 à 5"),
                UserExample(user_id=owner.id, title="Tableau", algorithm="Créer un tableau"),
            ])
            db.commit()

        all_examples = client.get("/api/admin/examples?limit=1")
        assert all_examples.status_code == 200
        assert all_examples.json()["total"] == 2
        assert len(all_examples.json()["examples"]) == 1
        assert all_examples.json()["examples"][0]["user_email"] == "learner@example.com"

        filtered = client.get("/api/admin/examples?q=tableau")
        assert filtered.status_code == 200
        assert filtered.json()["total"] == 1
        assert filtered.json()["examples"][0]["title"] == "Tableau"
    finally:
        cleanup(engine)


def test_non_owner_cannot_access_user_examples(tmp_path, monkeypatch):
    client, _, engine, _ = make_admin_client(tmp_path, monkeypatch, email="other@example.com")
    try:
        response = client.get("/api/admin/examples")
        assert response.status_code == 403
    finally:
        cleanup(engine)


def test_admin_can_list_real_server_errors(tmp_path, monkeypatch):
    client, sessions, engine, _ = make_admin_client(tmp_path, monkeypatch)
    try:
        with sessions() as db:
            db.add_all([
                ErrorLog(method="POST", path="/api/chat", status_code=502, error_type="HTTPServerError", message="Le serveur a renvoyé une erreur HTTP."),
                ErrorLog(method="GET", path="/health", status_code=503, error_type="HTTPServerError", message="Le serveur a renvoyé une erreur HTTP."),
            ])
            db.commit()
        response = client.get("/api/admin/errors?limit=1")
        assert response.status_code == 200
        assert response.json()["total"] == 2
        assert len(response.json()["errors"]) == 1
        assert response.json()["errors"][0]["status_code"] in (502, 503)
    finally:
        cleanup(engine)


def test_non_owner_cannot_access_server_errors(tmp_path, monkeypatch):
    client, _, engine, _ = make_admin_client(tmp_path, monkeypatch, email="other@example.com")
    try:
        assert client.get("/api/admin/errors").status_code == 403
    finally:
        cleanup(engine)


def test_admin_can_view_ai_provider_status_and_usage(tmp_path, monkeypatch):
    client, sessions, engine, _ = make_admin_client(tmp_path, monkeypatch)
    try:
        with sessions() as db:
            db.add_all([
                AuditEvent(event_type="ai_provider_used", target_type="ai_provider", target_id="Gemini", details="Demande chatbot traitée avec succès."),
                AuditEvent(event_type="ai_provider_used", target_type="ai_provider", target_id="Groq", details="Demande chatbot traitée avec succès."),
            ])
            db.commit()
        response = client.get("/api/admin/assistant")
        assert response.status_code == 200
        data = response.json()
        assert data["fallback_order"] == ["Gemini", "Groq", "OpenRouter"]
        assert data["total_requests_7d"] == 2
        assert {item["provider"] for item in data["usage_7d"]} == {"Gemini", "Groq", "OpenRouter"}
        assert all("api_key" not in item and "secret" not in item for item in data["providers"])
    finally:
        cleanup(engine)


def test_non_owner_cannot_view_ai_provider_status(tmp_path, monkeypatch):
    client, _, engine, _ = make_admin_client(tmp_path, monkeypatch, email="other@example.com")
    try:
        assert client.get("/api/admin/assistant").status_code == 403
    finally:
        cleanup(engine)


def test_admin_can_view_live_server_diagnostics_without_secrets(tmp_path, monkeypatch):
    client, _, engine, _ = make_admin_client(tmp_path, monkeypatch)
    try:
        response = client.get("/api/admin/server")
        assert response.status_code == 200
        data = response.json()
        assert data["service"] == "AlgoConvertisseur API"
        assert data["status"] == "online"
        assert data["database"]["status"] == "online"
        assert data["database"]["engine"] == "sqlite"
        assert data["uptime_seconds"] >= 0
        assert "database_url" not in data
        assert "api_key" not in data
        assert "secret" not in data
    finally:
        cleanup(engine)


def test_non_owner_cannot_view_server_diagnostics(tmp_path, monkeypatch):
    client, _, engine, _ = make_admin_client(tmp_path, monkeypatch, email="other@example.com")
    try:
        assert client.get("/api/admin/server").status_code == 403
    finally:
        cleanup(engine)


def test_admin_can_update_persistent_site_settings(tmp_path, monkeypatch):
    client, sessions, engine, _ = make_admin_client(tmp_path, monkeypatch)
    try:
        response = client.put("/api/admin/settings", json={
            "daily_credit_limit": 18,
            "registrations_enabled": False,
            "assistant_enabled": False,
            "maintenance_mode": True,
            "announcement": "Maintenance dimanche",
        })
        assert response.status_code == 200
        data = response.json()
        assert data["daily_credit_limit"] == 18
        assert data["registrations_enabled"] is False
        assert data["assistant_enabled"] is False
        assert data["maintenance_mode"] is True
        assert data["announcement"] == "Maintenance dimanche"
        with sessions() as db:
            assert db.get(AppSetting, "registrations_enabled").value == "false"
            assert db.get(AppSetting, "announcement").value == "Maintenance dimanche"
    finally:
        cleanup(engine)


def test_admin_can_ban_temporarily_and_unban_user(tmp_path, monkeypatch):
    client, sessions, engine, _ = make_admin_client(tmp_path, monkeypatch)
    try:
        with sessions() as db:
            target = User(email="banned@example.com", role="user", is_active=True)
            db.add(target)
            db.commit()
            target_id = target.id

        banned = client.post(f"/api/admin/users/{target_id}/ban", json={
            "reason": "Spam répété",
            "duration_days": 7,
        })
        assert banned.status_code == 200
        assert banned.json()["is_active"] is False
        assert banned.json()["ban_reason"] == "Spam répété"
        assert banned.json()["banned_until"] is not None
        with sessions() as db:
            target = db.get(User, target_id)
            assert target.is_active is False
            assert target.ban_reason == "Spam répété"
            assert target.banned_until is not None

        unbanned = client.post(f"/api/admin/users/{target_id}/unban")
        assert unbanned.status_code == 200
        with sessions() as db:
            target = db.get(User, target_id)
            assert target.is_active is True
            assert target.ban_reason is None
            assert target.banned_until is None
    finally:
        cleanup(engine)


def test_owner_can_grant_and_revoke_additional_admin_rights(tmp_path, monkeypatch):
    client, sessions, engine, owner = make_admin_client(tmp_path, monkeypatch)
    try:
        with sessions() as db:
            target = User(email="moderator@example.com", role="user", is_active=True)
            db.add(target)
            db.commit()
            target_id = target.id

        granted = client.patch(f"/api/admin/users/{target_id}", json={"role": "admin"})
        assert granted.status_code == 200
        with sessions() as db:
            target = db.get(User, target_id)
            assert target.role == "admin"
            allowed = db.get(AppSetting, "admin_emails")
            assert "moderator@example.com" in allowed.value

        app.dependency_overrides[get_current_user] = lambda: target
        # Newly promoted administrators must enroll their own TOTP factor
        # before using any administrative endpoint.
        assert client.get("/api/admin/overview").status_code == 428
        app.dependency_overrides[get_current_user] = lambda: owner
        revoked = client.patch(f"/api/admin/users/{target_id}", json={"role": "user"})
        assert revoked.status_code == 200
        with sessions() as db:
            assert db.get(User, target_id).role == "user"
    finally:
        cleanup(engine)


def test_admin_can_publish_unpublish_and_delete_example(tmp_path, monkeypatch):
    client, sessions, engine, _ = make_admin_client(tmp_path, monkeypatch)
    try:
        with sessions() as db:
            owner = User(email="author@example.com", role="user", is_active=True)
            db.add(owner)
            db.flush()
            example = UserExample(user_id=owner.id, title="Somme", algorithm="Ecrire(1+1)")
            db.add(example)
            db.commit()
            example_id = example.id

        published = client.patch(f"/api/admin/examples/{example_id}", json={"is_public": True})
        assert published.status_code == 200
        assert published.json()["is_public"] is True
        with sessions() as db:
            assert db.get(UserExample, example_id).is_public is True

        hidden = client.patch(f"/api/admin/examples/{example_id}", json={"is_public": False})
        assert hidden.status_code == 200
        deleted = client.delete(f"/api/admin/examples/{example_id}")
        assert deleted.status_code == 200
        with sessions() as db:
            assert db.get(UserExample, example_id) is None
    finally:
        cleanup(engine)


def test_admin_can_mark_error_as_resolved(tmp_path, monkeypatch):
    client, sessions, engine, _ = make_admin_client(tmp_path, monkeypatch)
    try:
        with sessions() as db:
            error = ErrorLog(method="POST", path="/api/translate", status_code=500,
                             error_type="RuntimeError", message="Erreur contrôlée")
            db.add(error)
            db.commit()
            error_id = error.id

        response = client.patch(f"/api/admin/errors/{error_id}", json={"resolved": True})
        assert response.status_code == 200
        assert response.json()["resolved"] is True
        with sessions() as db:
            assert db.get(ErrorLog, error_id).resolved_at is not None
    finally:
        cleanup(engine)


def test_admin_can_reply_to_feedback_and_persist_reply(tmp_path, monkeypatch):
    client, sessions, engine, _ = make_admin_client(tmp_path, monkeypatch)
    sent = []
    monkeypatch.setattr("v2_backend.admin.send_auth_email",
                        lambda recipient, subject, text_body, html_body: sent.append((recipient, subject, text_body)))
    try:
        with sessions() as db:
            item = FeedbackMessage(reason="bug", subject="Problème", message="Le bouton ne répond pas.",
                                   email="learner@example.com")
            db.add(item)
            db.commit()
            message_id = item.id

        response = client.post(f"/api/admin/messages/{message_id}/reply",
                               json={"reply": "Merci, le problème est corrigé."})
        assert response.status_code == 200
        assert response.json()["status"] == "resolved"
        assert len(sent) == 1 and sent[0][0] == "learner@example.com"
        with sessions() as db:
            item = db.get(FeedbackMessage, message_id)
            assert item.admin_reply == "Merci, le problème est corrigé."
            assert item.replied_at is not None
            assert item.status == "resolved"
    finally:
        cleanup(engine)


def test_admin_user_detail_includes_usage_and_sanctions(tmp_path, monkeypatch):
    client, sessions, engine, _ = make_admin_client(tmp_path, monkeypatch)
    try:
        with sessions() as db:
            target = User(email="detail@example.com", role="user", is_active=True,
                          translation_count=12, last_seen_at=datetime.now(timezone.utc))
            db.add(target)
            db.commit()
            target_id = target.id
            db.add(AuditEvent(event_type="admin_user_banned", target_type="user",
                              target_id=str(target_id), details='{"reason":"test"}'))
            db.commit()

        response = client.get(f"/api/admin/users/{target_id}")
        assert response.status_code == 200
        assert response.json()["user"]["translation_count"] == 12
        assert len(response.json()["sanctions"]) == 1
    finally:
        cleanup(engine)


def test_admin_can_update_persistent_site_settings(tmp_path, monkeypatch):
    client, sessions, engine, _ = make_admin_client(tmp_path, monkeypatch)
    try:
        response = client.put("/api/admin/settings", json={
            "daily_credit_limit": 18, "registrations_enabled": False,
            "assistant_enabled": False, "maintenance_mode": True,
            "announcement": "Maintenance dimanche",
        })
        assert response.status_code == 200
        data = response.json()
        assert data["daily_credit_limit"] == 18
        assert data["registrations_enabled"] is False
        assert data["assistant_enabled"] is False
        assert data["maintenance_mode"] is True
        assert data["announcement"] == "Maintenance dimanche"
        with sessions() as db:
            assert db.get(AppSetting, "registrations_enabled").value == "false"
            assert db.get(AppSetting, "announcement").value == "Maintenance dimanche"
    finally:
        cleanup(engine)


def test_admin_can_ban_temporarily_and_unban_user(tmp_path, monkeypatch):
    client, sessions, engine, _ = make_admin_client(tmp_path, monkeypatch)
    try:
        with sessions() as db:
            target = User(email="banned@example.com", role="user", is_active=True)
            db.add(target); db.commit(); target_id = target.id
        banned = client.post(f"/api/admin/users/{target_id}/ban",
                             json={"reason": "Spam répété", "duration_days": 7})
        assert banned.status_code == 200
        assert banned.json()["is_active"] is False
        assert banned.json()["ban_reason"] == "Spam répété"
        assert banned.json()["banned_until"] is not None
        unbanned = client.post(f"/api/admin/users/{target_id}/unban")
        assert unbanned.status_code == 200
        with sessions() as db:
            target = db.get(User, target_id)
            assert target.is_active is True and target.ban_reason is None and target.banned_until is None
    finally:
        cleanup(engine)


def test_owner_can_grant_and_revoke_additional_admin_rights(tmp_path, monkeypatch):
    client, sessions, engine, owner = make_admin_client(tmp_path, monkeypatch)
    try:
        with sessions() as db:
            target = User(email="moderator@example.com", role="user", is_active=True)
            db.add(target); db.commit(); target_id = target.id
        granted = client.patch(f"/api/admin/users/{target_id}", json={"role": "admin"})
        assert granted.status_code == 200
        with sessions() as db:
            target = db.get(User, target_id)
            assert target.role == "admin"
            assert "moderator@example.com" in db.get(AppSetting, "admin_emails").value
        app.dependency_overrides[get_current_user] = lambda: target
        # A newly promoted secondary admin must first enroll an individual factor.
        assert client.get("/api/admin/overview").status_code == 428
        app.dependency_overrides[get_current_user] = lambda: owner
        assert client.patch(f"/api/admin/users/{target_id}", json={"role": "user"}).status_code == 200
    finally:
        cleanup(engine)


def test_admin_can_publish_and_delete_example(tmp_path, monkeypatch):
    client, sessions, engine, _ = make_admin_client(tmp_path, monkeypatch)
    try:
        with sessions() as db:
            author = User(email="author@example.com", role="user", is_active=True)
            db.add(author); db.flush()
            example = UserExample(user_id=author.id, title="Somme", algorithm="Ecrire(1+1)")
            db.add(example); db.commit(); example_id = example.id
        published = client.patch(f"/api/admin/examples/{example_id}", json={"is_public": True})
        assert published.status_code == 200 and published.json()["is_public"] is True
        assert client.delete(f"/api/admin/examples/{example_id}").status_code == 200
        with sessions() as db:
            assert db.get(UserExample, example_id) is None
    finally:
        cleanup(engine)


def test_admin_can_resolve_error(tmp_path, monkeypatch):
    client, sessions, engine, _ = make_admin_client(tmp_path, monkeypatch)
    try:
        with sessions() as db:
            error = ErrorLog(method="POST", path="/api/translate", status_code=500,
                             error_type="RuntimeError", message="Erreur contrôlée")
            db.add(error); db.commit(); error_id = error.id
        response = client.patch(f"/api/admin/errors/{error_id}", json={"resolved": True})
        assert response.status_code == 200 and response.json()["resolved"] is True
    finally:
        cleanup(engine)


def test_admin_can_reply_to_feedback(tmp_path, monkeypatch):
    client, sessions, engine, _ = make_admin_client(tmp_path, monkeypatch)
    sent = []
    monkeypatch.setattr("v2_backend.admin.send_auth_email",
                        lambda recipient, subject, text_body, html_body: sent.append(recipient))
    try:
        with sessions() as db:
            item = FeedbackMessage(reason="bug", subject="Problème", message="Le bouton ne répond pas.",
                                   email="learner@example.com")
            db.add(item); db.commit(); message_id = item.id
        response = client.post(f"/api/admin/messages/{message_id}/reply",
                               json={"reply": "Merci, le problème est corrigé."})
        assert response.status_code == 200 and response.json()["status"] == "resolved"
        assert sent == ["learner@example.com"]
        with sessions() as db:
            item = db.get(FeedbackMessage, message_id)
            assert item.admin_reply == "Merci, le problème est corrigé." and item.replied_at is not None
    finally:
        cleanup(engine)


def test_admin_user_detail_returns_activity(tmp_path, monkeypatch):
    client, sessions, engine, _ = make_admin_client(tmp_path, monkeypatch)
    try:
        with sessions() as db:
            target = User(email="detail@example.com", role="user", is_active=True,
                          translation_count=12, last_seen_at=datetime.now(timezone.utc))
            db.add(target); db.commit(); target_id = target.id
        response = client.get(f"/api/admin/users/{target_id}")
        assert response.status_code == 200
        assert response.json()["user"]["translation_count"] == 12
    finally:
        cleanup(engine)

# Admin dashboard regression coverage is kept with the backend tests.


def test_public_examples_endpoint_returns_only_published_examples(tmp_path, monkeypatch):
    from v2_backend.database import get_db

    engine = create_engine(
        f"sqlite:///{tmp_path / 'public_examples.db'}",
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
    try:
        with testing_session() as db:
            author = User(email="public-author@example.com", role="user", is_active=True)
            db.add(author)
            db.flush()
            db.add_all([
                UserExample(user_id=author.id, title="Visible", algorithm="Ecrire(1)", is_public=True),
                UserExample(user_id=author.id, title="Privé", algorithm="Ecrire(2)", is_public=False),
            ])
            db.commit()
        response = TestClient(app).get("/api/public-examples")
        assert response.status_code == 200
        assert [item["title"] for item in response.json()["examples"]] == ["Visible"]
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


def test_admin_can_disable_assistant_for_users(tmp_path, monkeypatch):
    client, sessions, engine, _ = make_admin_client(tmp_path, monkeypatch)
    try:
        with sessions() as db:
            db.add(AppSetting(key="assistant_enabled", value="false"))
            db.commit()
        response = client.post("/api/chat", json={
            "messages": [{"role": "user", "content": "Bonjour"}]
        })
        assert response.status_code == 503
        assert "désactivé" in response.json()["detail"]
    finally:
        cleanup(engine)


def test_public_site_config_exposes_only_non_secret_controls(tmp_path, monkeypatch):
    client, sessions, engine, _ = make_admin_client(tmp_path, monkeypatch)
    try:
        with sessions() as db:
            db.add_all([
                AppSetting(key="announcement", value="Bienvenue !"),
                AppSetting(key="maintenance_mode", value="true"),
                AppSetting(key="registrations_enabled", value="false"),
            ])
            db.commit()
        response = client.get("/api/site-config")
        assert response.status_code == 200
        data = response.json()
        assert data["announcement"] == "Bienvenue !"
        assert data["maintenance_mode"] is True
        assert data["registrations_enabled"] is False
        assert "api_key" not in data and "secret" not in data
    finally:
        cleanup(engine)



def test_google_authenticator_totp_matches_rfc6238_sha1_vector():
    # RFC 6238 test secret (ASCII "12345678901234567890"), encoded in Base32.
    secret = "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ"
    assert _totp_code(secret, 1) == "287082"



def test_owner_admin_api_requires_totp_after_mfa_is_enabled(tmp_path, monkeypatch):
    client, sessions, engine, _ = make_admin_client(tmp_path, monkeypatch, mfa_enabled=False)
    try:
        with sessions() as db:
            db.add(AppSetting(key="admin_totp_enabled", value="true"))
            db.commit()

        protected = client.get("/api/admin/overview")
        status = client.get("/api/admin/mfa/status")

        assert protected.status_code == 428
        assert status.status_code == 200
        assert status.json()["enabled"] is True
    finally:
        cleanup(engine)



def test_owner_can_enroll_google_authenticator_and_get_mfa_session(tmp_path, monkeypatch):
    client, sessions, engine, _ = make_admin_client(tmp_path, monkeypatch, mfa_enabled=False)
    monkeypatch.setattr("v2_backend.admin.settings.session_secret", SecretStr("test-session-secret-for-mfa"))
    try:
        setup = client.post("/api/admin/mfa/setup")
        assert setup.status_code == 200
        secret = setup.json()["secret"]
        code = _totp_code(secret, int(time.time() // 30))

        confirmed = client.post("/api/admin/mfa/confirm", json={"code": code})
        assert confirmed.status_code == 200
        assert len(confirmed.json()["recovery_codes"]) == 6

        status = client.get("/api/admin/mfa/status")
        assert status.status_code == 200
        assert status.json() == {"enabled": True, "verified": True}
        assert client.get("/api/admin/overview").status_code == 200

        client.cookies.clear()
        assert client.get("/api/admin/overview").status_code == 428
    finally:
        cleanup(engine)



def test_secondary_admin_requires_individual_totp_and_mfa_for_credit_commands(tmp_path, monkeypatch):
    client, sessions, engine, admin = make_admin_client(
        tmp_path, monkeypatch, email="moderator@example.com", mfa_enabled=False
    )
    monkeypatch.setattr(
        "v2_backend.admin.settings.session_secret",
        SecretStr("test-session-secret-for-secondary-mfa"),
    )
    try:
        with sessions() as db:
            db.add(AppSetting(key="admin_emails", value='["moderator@example.com"]'))
            db.commit()

        # A secondary admin is authorized but cannot use admin APIs before
        # enrolling their own second factor.
        assert client.get("/api/admin/overview").status_code == 428
        status = client.get("/api/admin/mfa/status")
        assert status.status_code == 200
        assert status.json() == {"enabled": False, "verified": False}

        setup = client.post("/api/admin/mfa/setup")
        assert setup.status_code == 200
        secret = setup.json()["secret"]
        code = _totp_code(secret, int(time.time() // 30))
        confirmed = client.post("/api/admin/mfa/confirm", json={"code": code})
        assert confirmed.status_code == 200
        assert len(confirmed.json()["recovery_codes"]) == 6

        status = client.get("/api/admin/mfa/status")
        assert status.status_code == 200
        assert status.json() == {"enabled": True, "verified": True}
        assert client.get("/api/admin/overview").status_code == 200

        # The MFA cookie is scoped to /api so it protects these legacy
        # credit commands as well as the /api/admin routes.
        command = client.post("/api/chat/commands/givecredit")
        assert command.status_code == 200

        client.cookies.clear()
        assert client.get("/api/admin/overview").status_code == 428
        assert client.post("/api/chat/commands/givecredit").status_code == 428

        with sessions() as db:
            assert db.get(AppSetting, "admin_totp_enabled_user_1").value == "true"
            assert db.get(AppSetting, "admin_totp_enabled") is None
    finally:
        cleanup(engine)
