from datetime import datetime, timezone

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from v2_backend.auth import _resolve_google_user
from v2_backend.database import Base
from v2_backend.models import OAuthAccount, User


def make_db(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'google.db'}")
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine, expire_on_commit=False)()


def test_google_does_not_link_unverified_local_account(tmp_path):
    db = make_db(tmp_path)
    db.add(User(email="existing@example.com", role="user"))
    db.commit()

    with pytest.raises(HTTPException) as error:
        _resolve_google_user(db, {
            "email": "existing@example.com",
            "sub": "google-sub-1",
            "email_verified": True,
        })
    assert error.value.status_code == 409
    assert db.query(OAuthAccount).count() == 0
    db.close()


def test_google_links_verified_local_account(tmp_path):
    db = make_db(tmp_path)
    user = User(
        email="verified@example.com",
        role="user",
        email_verified_at=datetime.now(timezone.utc),
    )
    db.add(user)
    db.commit()

    resolved = _resolve_google_user(db, {
        "email": "verified@example.com",
        "sub": "google-sub-2",
        "email_verified": True,
    })
    assert resolved.id == user.id
    assert db.query(OAuthAccount).count() == 1
    db.close()


def test_google_creates_new_user_as_regular_user(tmp_path):
    db = make_db(tmp_path)
    user = _resolve_google_user(db, {
        "email": "new-google@example.com",
        "sub": "google-sub-3",
        "name": "New User",
        "email_verified": True,
    })
    assert user.role == "user"
    assert user.email_verified_at is not None
    db.close()
