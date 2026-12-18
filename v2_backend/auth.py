from datetime import datetime, timedelta, timezone
import secrets

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from .config import get_settings
from .database import get_db
from .models import User, UserSession
from .security import hash_password, hash_token, new_opaque_token, verify_password

router = APIRouter(prefix="/api/auth", tags=["auth"])
SESSION_COOKIE = "algo_session"
CSRF_COOKIE = "algo_csrf"
SESSION_DAYS = 14


class Credentials(BaseModel):
    email: EmailStr
    password: str = Field(min_length=12, max_length=1024)


def _new_session(db: Session, user: User, response: Response):
    raw_session = new_opaque_token()
    raw_csrf = new_opaque_token()
    expires = datetime.now(timezone.utc) + timedelta(days=SESSION_DAYS)
    db.add(UserSession(user_id=user.id, token_hash=hash_token(raw_session),
                       csrf_hash=hash_token(raw_csrf), expires_at=expires))
    db.commit()
    secure = get_settings().environment.lower() == "production"
    response.set_cookie(SESSION_COOKIE, raw_session, httponly=True, secure=secure,
                        samesite="lax", max_age=SESSION_DAYS * 86400, path="/")
    response.set_cookie(CSRF_COOKIE, raw_csrf, httponly=False, secure=secure,
                        samesite="lax", max_age=SESSION_DAYS * 86400, path="/")


def get_current_user(request: Request, db: Session = Depends(get_db)) -> User:
    raw = request.cookies.get(SESSION_COOKIE)
    if not raw:
        raise HTTPException(status_code=401, detail="Authentification requise.")
    session = db.scalar(select(UserSession).where(UserSession.token_hash == hash_token(raw)))
    if not session:\n        raise HTTPException(status_code=401, detail="Session expirée.")\n    expires_at = session.expires_at\n    if expires_at.tzinfo is None:\n        expires_at = expires_at.replace(tzinfo=timezone.utc)\n    if expires_at <= datetime.now(timezone.utc):
        raise HTTPException(status_code=401, detail="Session expirée.")
    user = db.get(User, session.user_id)
    if not user or not user.is_active:
        raise HTTPException(status_code=401, detail="Compte indisponible.")
    return user


def require_csrf(request: Request, db: Session, user: User):
    cookie = request.cookies.get(CSRF_COOKIE)
    header = request.headers.get("x-csrf-token")
    raw_session = request.cookies.get(SESSION_COOKIE, "")
    if not cookie or not header or not secrets.compare_digest(cookie, header):
        raise HTTPException(status_code=403, detail="Vérification de sécurité échouée.")
    session = db.scalar(select(UserSession).where(UserSession.token_hash == hash_token(raw_session)))
    if not session or not secrets.compare_digest(session.csrf_hash, hash_token(cookie)):
        raise HTTPException(status_code=403, detail="Jeton de sécurité invalide.")


@router.post("/register", status_code=201)
def register(data: Credentials, response: Response, db: Session = Depends(get_db)):
    email = str(data.email).strip().lower()
    if db.scalar(select(User.id).where(User.email == email)):
        raise HTTPException(status_code=409, detail="Impossible de créer ce compte avec ces informations.")
    user = User(email=email, password_hash=hash_password(data.password), role="user")
    db.add(user)
    db.commit()
    db.refresh(user)
    _new_session(db, user, response)
    return {"id": user.id, "email": user.email, "role": user.role, "email_verified": False}


@router.post("/login")
def login(data: Credentials, response: Response, db: Session = Depends(get_db)):
    email = str(data.email).strip().lower()
    user = db.scalar(select(User).where(User.email == email))
    if not user or not user.password_hash or not verify_password(user.password_hash, data.password) or not user.is_active:
        raise HTTPException(status_code=401, detail="Adresse e-mail ou mot de passe incorrect.")
    _new_session(db, user, response)
    return {"id": user.id, "email": user.email, "role": user.role}


@router.get("/me")
def me(user: User = Depends(get_current_user)):
    return {"id": user.id, "email": user.email, "display_name": user.display_name, "role": user.role}


@router.post("/logout")
def logout(request: Request, response: Response, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    require_csrf(request, db, user)
    raw = request.cookies.get(SESSION_COOKIE, "")
    session = db.scalar(select(UserSession).where(UserSession.token_hash == hash_token(raw)))
    if session:
        db.delete(session)
        db.commit()
    response.delete_cookie(SESSION_COOKIE, path="/", samesite="lax")
    response.delete_cookie(CSRF_COOKIE, path="/", samesite="lax")
    return {"ok": True}
