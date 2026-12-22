from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from v2_backend.auth import get_current_user
from v2_backend.database import Base, get_db
from v2_backend.main import app
from v2_backend.models import AuditEvent, DailyUsage, ErrorLog, FeedbackMessage, User, UserExample


def make_admin_client(tmp_path, monkeypatch, *, email="ravokmp@gmail.com", role="admin"):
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
    with testing_session() as db:
        db.add(admin)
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
        assert payload["daily_credit_limit"] == 10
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
        assert response.status_code == 400
        with sessions() as db:
            assert db.get(User, target_id).role == "user"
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
