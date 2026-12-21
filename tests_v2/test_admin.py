from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from v2_backend.auth import get_current_user
from v2_backend.database import Base, get_db
from v2_backend.main import app
from v2_backend.models import DailyUsage, User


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


def test_admin_can_set_user_daily_credits_within_ten_credit_limit(tmp_path, monkeypatch):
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
