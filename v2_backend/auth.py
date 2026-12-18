from datetime import datetime, timedelta, timezone
import secrets

from authlib.integrations.starlette_client import OAuth
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from .config import get_settings
from .database import get_db
from .email_service import send_auth_email
from .limits import limiter
from .models import EmailToken, OAuthAccount, User, UserSession
from .security import hash_password, hash_token, new_opaque_token, verify_password

router = APIRouter(prefix="/api/auth", tags=["auth"])
SESSION_COOKIE = "algo_session"
CSRF_COOKIE = "algo_csrf"
SESSION_DAYS = 14
VERIFY_MINUTES = 15
RESET_MINUTES = 15

settings = get_settings()
oauth = OAuth()
if settings.google_client_id and settings.google_client_secret:
    oauth.register(
        name="google",
        client_id=settings.google_client_id,
        client_secret=settings.google_client_secret.get_secret_value(),
        server_metadata_url="https://accounts.google.com/.well-known/openid-configuration",
        client_kwargs={"scope": "openid email profile"},
    )


class Credentials(BaseModel):
    email: EmailStr
    password: str = Field(min_length=12, max_length=1024)


class EmailRequest(BaseModel):
    email: EmailStr


class TokenRequest(BaseModel):
    token: str = Field(min_length=20, max_length=200)


class PasswordReset(BaseModel):
    token: str = Field(min_length=20, max_length=200)
    new_password: str = Field(min_length=12, max_length=1024)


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


def _issue_email_token(db: Session, user: User, purpose: str, lifetime: timedelta) -> str:
    db.execute(delete(EmailToken).where(EmailToken.user_id == user.id, EmailToken.purpose == purpose))
    raw = new_opaque_token()
    db.add(EmailToken(user_id=user.id, token_hash=hash_token(raw), purpose=purpose,
                      expires_at=datetime.now(timezone.utc) + lifetime))
    db.commit()
    return raw


def _consume_email_token(db: Session, raw: str, purpose: str) -> tuple[EmailToken, User]:
    token = db.scalar(select(EmailToken).where(
        EmailToken.token_hash == hash_token(raw), EmailToken.purpose == purpose,
        EmailToken.consumed_at.is_(None),
    ))
    if not token:
        raise HTTPException(status_code=400, detail="Ce lien est invalide ou a déjà été utilisé.")
    expires = token.expires_at
    if expires.tzinfo is None:
        expires = expires.replace(tzinfo=timezone.utc)
    if expires <= datetime.now(timezone.utc):
        raise HTTPException(status_code=400, detail="Ce lien a expiré. Demande-en un nouveau.")
    user = db.get(User, token.user_id)
    if not user or not user.is_active:
        raise HTTPException(status_code=400, detail="Ce lien n'est plus valide.")
    token.consumed_at = datetime.now(timezone.utc)
    return token, user


def get_current_user(request: Request, db: Session = Depends(get_db)) -> User:
    raw = request.cookies.get(SESSION_COOKIE)
    if not raw:
        raise HTTPException(status_code=401, detail="Authentification requise.")
    session = db.scalar(select(UserSession).where(UserSession.token_hash == hash_token(raw)))
    if not session:
        raise HTTPException(status_code=401, detail="Session expirée.")
    expires_at = session.expires_at
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)
    if expires_at <= datetime.now(timezone.utc):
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


def _resolve_google_user(db: Session, claims: dict) -> User:
    email = str(claims["email"]).strip().lower()
    subject = str(claims["sub"])
    linked = db.scalar(select(OAuthAccount).where(
        OAuthAccount.provider == "google", OAuthAccount.provider_subject == subject
    ))
    if linked:
        user = db.get(User, linked.user_id)
        if not user:
            raise HTTPException(status_code=403, detail="Ce compte est indisponible.")
        return user
    user = db.scalar(select(User).where(User.email == email))
    if user:
        if user.email_verified_at is None:
            raise HTTPException(status_code=409, detail="Un compte existe déjà avec cette adresse. Vérifie d'abord ton adresse e-mail.")
    else:
        user = User(email=email, display_name=claims.get("name"), role="user",
                    email_verified_at=datetime.now(timezone.utc))
        db.add(user)
        db.flush()
    db.add(OAuthAccount(user_id=user.id, provider="google", provider_subject=subject))
    db.commit()
    db.refresh(user)
    return user


@router.post("/register", status_code=201)
@limiter.limit("5/minute")
def register(request: Request, data: Credentials, db: Session = Depends(get_db)):
    email = str(data.email).strip().lower()
    if db.scalar(select(User.id).where(User.email == email)):
        raise HTTPException(status_code=409, detail="Impossible de créer ce compte avec ces informations.")
    user = User(email=email, password_hash=hash_password(data.password), role="user")
    db.add(user)
    db.commit()
    db.refresh(user)
    raw = _issue_email_token(db, user, "verify_email", timedelta(minutes=VERIFY_MINUTES))
    url = f"{settings.public_base_url.rstrip('/')}/connexion?verification_token={raw}"
    try:
        send_auth_email(user.email, "Vérifie ton adresse — AlgoConvertisseur",
                        f"Bienvenue ! Pour confirmer ton adresse e-mail, ouvre ce lien :\n\n{url}\n\nCe lien expire dans 15 minutes.")
    except Exception:
        raise HTTPException(status_code=503, detail="Le compte est créé, mais l'envoi de l'e-mail a échoué. Réessaie avec le renvoi du lien.")
    return {"message": "Compte créé. Consulte ta boîte e-mail pour vérifier ton adresse.", "email_verified": False}


@router.post("/verify-email")
@limiter.limit("10/minute")
def verify_email(request: Request, data: TokenRequest, db: Session = Depends(get_db)):
    token, user = _consume_email_token(db, data.token, "verify_email")
    user.email_verified_at = datetime.now(timezone.utc)
    db.commit()
    return {"ok": True, "message": "Adresse e-mail vérifiée. Tu peux maintenant te connecter."}


@router.post("/resend-verification")
@limiter.limit("3/hour")
def resend_verification(request: Request, data: EmailRequest, db: Session = Depends(get_db)):
    email = str(data.email).strip().lower()
    user = db.scalar(select(User).where(User.email == email, User.is_active.is_(True)))
    if user and user.email_verified_at is None and user.password_hash:
        raw = _issue_email_token(db, user, "verify_email", timedelta(minutes=VERIFY_MINUTES))
        url = f"{settings.public_base_url.rstrip('/')}/connexion?verification_token={raw}"
        try:
            send_auth_email(user.email, "Vérifie ton adresse — AlgoConvertisseur",
                            f"Pour confirmer ton adresse e-mail, ouvre ce lien :\n\n{url}\n\nCe lien expire dans 15 minutes.")
        except Exception:
            raise HTTPException(status_code=503, detail="L'envoi de l'e-mail a échoué. Réessaie plus tard.")
    return {"message": "Si un compte en attente existe pour cette adresse, un nouveau lien vient d'être envoyé."}


@router.post("/login")
@limiter.limit("5/minute")
def login(request: Request, data: Credentials, response: Response, db: Session = Depends(get_db)):
    email = str(data.email).strip().lower()
    user = db.scalar(select(User).where(User.email == email))
    if not user or not user.password_hash or not verify_password(user.password_hash, data.password) or not user.is_active:
        raise HTTPException(status_code=401, detail="Adresse e-mail ou mot de passe incorrect.")
    if user.email_verified_at is None:
        raise HTTPException(status_code=403, detail="Vérifie ton adresse e-mail avant de te connecter.")
    _new_session(db, user, response)
    return {"id": user.id, "email": user.email, "role": user.role}


@router.post("/request-password-reset")
@limiter.limit("3/hour")
def request_password_reset(request: Request, data: EmailRequest, db: Session = Depends(get_db)):
    email = str(data.email).strip().lower()
    user = db.scalar(select(User).where(User.email == email, User.is_active.is_(True)))
    if user and user.password_hash and user.email_verified_at is not None:
        raw = _issue_email_token(db, user, "reset_password", timedelta(minutes=RESET_MINUTES))
        url = f"{settings.public_base_url.rstrip('/')}/connexion?reset_token={raw}"
        try:
            send_auth_email(user.email, "Réinitialise ton mot de passe — AlgoConvertisseur",
                            f"Pour choisir un nouveau mot de passe, ouvre ce lien :\n\n{url}\n\nCe lien expire dans 15 minutes. Si tu n'as pas demandé cette opération, ignore ce message.")
        except Exception:
            # Keep the public response generic to avoid disclosing account existence.
            pass
    return {"message": "Si un compte vérifié existe pour cette adresse, un lien de réinitialisation a été envoyé."}


@router.post("/reset-password")
@limiter.limit("5/minute")
def reset_password(request: Request, data: PasswordReset, db: Session = Depends(get_db)):
    token, user = _consume_email_token(db, data.token, "reset_password")
    user.password_hash = hash_password(data.new_password)
    db.execute(delete(UserSession).where(UserSession.user_id == user.id))
    db.commit()
    return {"ok": True, "message": "Mot de passe modifié. Toutes les sessions précédentes ont été fermées."}


@router.get("/google/start")
@limiter.limit("10/minute")
async def google_start(request: Request):
    if not settings.google_client_id or not settings.google_client_secret or not settings.google_redirect_uri:
        raise HTTPException(status_code=503, detail="La connexion Google n'est pas encore configurée.")
    return await oauth.google.authorize_redirect(request, settings.google_redirect_uri)


@router.get("/google/callback")
@limiter.limit("10/minute")
async def google_callback(request: Request, db: Session = Depends(get_db)):
    if not settings.google_client_id or not settings.google_client_secret:
        raise HTTPException(status_code=503, detail="La connexion Google n'est pas configurée.")
    try:
        token = await oauth.google.authorize_access_token(request)
        claims = token.get("userinfo")
        if not claims:
            claims = await oauth.google.parse_id_token(request, token)
    except Exception:
        raise HTTPException(status_code=400, detail="La connexion Google a échoué. Réessaie.")
    if not claims or not claims.get("sub") or not claims.get("email") or claims.get("email_verified") is not True:
        raise HTTPException(status_code=403, detail="Google n'a pas confirmé cette adresse e-mail.")
    user = _resolve_google_user(db, claims)
    if not user.is_active:
        raise HTTPException(status_code=403, detail="Ce compte est indisponible.")
    response = RedirectResponse(url="/connexion?connexion=google", status_code=303)
    _new_session(db, user, response)
    return response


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
