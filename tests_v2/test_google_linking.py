from datetime import datetime, timezone

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from v2_backend.auth import _sync_user
from v2_backend.database import Base
from v2_backend.models import User


def make_db(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'firebase_linking.db'}")
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine, expire_on_commit=False)()


def test_firebase_links_existing_verified_email_account(tmp_path):
    db = make_db(tmp_path)
    user = User(
        email="existing@example.com",
        role="user",
        email_verified_at=datetime.now(timezone.utc),
    )
    db.add(user)
    db.commit()

    resolved = _sync_user(db, {
        "uid": "firebase-sub-1",
        "email": "existing@example.com",
        "email_verified": True,
    })
    assert resolved.id == user.id
    assert resolved.firebase_uid == "firebase-sub-1"
    assert resolved.verification_required is False
    db.close()


def test_firebase_does_not_link_unverified_existing_email(tmp_path):
    db = make_db(tmp_path)
    db.add(User(email="existing@example.com", role="user"))
    db.commit()

    with pytest.raises(HTTPException) as error:
        _sync_user(db, {
            "uid": "firebase-sub-2",
            "email": "existing@example.com",
            "email_verified": False,
        })
    assert error.value.status_code == 409
    db.close()


def test_firebase_creates_new_regular_user(tmp_path):
    db = make_db(tmp_path)
    user = _sync_user(db, {
        "uid": "firebase-sub-3",
        "email": "new@example.com",
        "email_verified": True,
        "name": "New User",
    })
    assert user.role == "user"
    assert user.firebase_uid == "firebase-sub-3"
    assert user.verification_required is True
    assert user.email_verified_at is None
    db.close()


def test_firebase_uid_cannot_take_over_another_user(tmp_path):
    db = make_db(tmp_path)
    db.add(User(
        firebase_uid="already-linked",
        email="person@example.com",
        role="admin",
    ))
    db.commit()

    with pytest.raises(HTTPException) as error:
        _sync_user(db, {
            "uid": "attacker-uid",
            "email": "person@example.com",
            "email_verified": True,
        })
    assert error.value.status_code == 409
    db.close()
