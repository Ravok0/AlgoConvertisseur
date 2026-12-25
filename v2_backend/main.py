"""Application FastAPI pour AlgoConvertisseur V2.

Le moteur historique de traduction reste la source de vérité pour le code C.
L'authentification Firebase est réservée aux fonctionnalités qui en ont besoin ;
la traduction publique conserve le contrat HTTP de la V1.
"""
import json
import re
import html

from pydantic import BaseModel, Field
from pathlib import Path

from fastapi import Depends, FastAPI, Request
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from sqlalchemy import select
from sqlalchemy.orm import Session
from slowapi import _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded

from converter.generator_c import generate_c
from .auth import router as auth_router
from .admin import router as admin_router
from .chat import router as chat_router
from .config import get_settings
from .limits import limiter
from .email_service import send_auth_email
from .auth import _claims_from_request, _sync_user
from .database import get_db, SessionLocal
from .models import AppSetting, AuditEvent, ErrorLog, FeedbackMessage, User, UserExample

settings = get_settings()
app = FastAPI(
    title="AlgoConvertisseur V2 API",
    docs_url=None if settings.environment.lower() == "production" else "/docs",
    redoc_url=None,
)
app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)
app.add_middleware(
    TrustedHostMiddleware,
    allowed_hosts=["*"] if settings.environment.lower() != "production" else settings.trusted_hosts,
)

ROOT = Path(__file__).resolve().parent.parent
WEB_DIR = ROOT / "interface"
MAX_BODY_SIZE = 100_000
MAX_ALGORITHM_LINES = 5_000
MAX_CHAT_BODY_SIZE = 12 * 1024 * 1024


class ChatBodyLimitMiddleware:
    """Bound chatbot request bodies, including requests without Content-Length."""

    def __init__(self, app, max_body_size: int):
        self.app = app
        self.max_body_size = max_body_size

    async def __call__(self, scope, receive, send):
        if scope.get("type") != "http" or scope.get("method") != "POST" or scope.get("path") != "/api/chat":
            await self.app(scope, receive, send)
            return

        headers = dict(scope.get("headers", []))
        raw_length = headers.get(b"content-length")
        if raw_length:
            try:
                if int(raw_length) > self.max_body_size:
                    await self._too_large(send)
                    return
            except ValueError:
                await self._too_large(send)
                return

        chunks = []
        total = 0
        while True:
            message = await receive()
            if message["type"] == "http.disconnect":
                return
            chunk = message.get("body", b"")
            total += len(chunk)
            if total > self.max_body_size:
                await self._too_large(send)
                return
            chunks.append(chunk)
            if not message.get("more_body", False):
                break

        body = b"".join(chunks)
        delivered = False

        async def replay_receive():
            nonlocal delivered
            if not delivered:
                delivered = True
                return {"type": "http.request", "body": body, "more_body": False}
            return await receive()

        await self.app(scope, replay_receive, send)

    @staticmethod
    async def _too_large(send):
        body = b'{"detail":"Chat request is too large. Reduce the size of attached files."}'
        await send({
            "type": "http.response.start",
            "status": 413,
            "headers": [(b"content-type", b"application/json; charset=utf-8"), (b"content-length", str(len(body)).encode())],
        })
        await send({"type": "http.response.body", "body": body})


app.add_middleware(ChatBodyLimitMiddleware, max_body_size=MAX_CHAT_BODY_SIZE)


def record_server_error(request: Request, status_code: int, error_type: str, message: str) -> None:
    # Keep only operational metadata; never persist request bodies, headers,
    # tokens, query strings, or exception traces that may contain secrets.
    try:
        with SessionLocal() as db:
            db.add(ErrorLog(
                method=(request.method or "GET")[:10],
                path=(request.url.path or "/")[:500],
                status_code=status_code,
                error_type=(error_type or "ServerError")[:120],
                message=(message or "Erreur interne du serveur.")[:500],
            ))
            db.commit()
    except Exception:
        # Logging must never break the user's request or mask the original error.
        pass


# Le mode maintenance est consulté rarement ; un cache court évite un aller-retour
# SQL pour chaque fichier statique et chaque appel API. Délai maximal de prise en
# compte d'un changement : 3 secondes.
_MAINTENANCE_CACHE_TTL = 3.0
_maintenance_cache_value = False
_maintenance_cache_checked_at = 0.0

def _site_maintenance_enabled() -> bool:
    global _maintenance_cache_value, _maintenance_cache_checked_at
    now = __import__("time").monotonic()
    if now - _maintenance_cache_checked_at >= _MAINTENANCE_CACHE_TTL:
        try:
            with SessionLocal() as db:
                item = db.get(AppSetting, "site_maintenance_mode")
                _maintenance_cache_value = item is not None and item.value.lower() == "true"
        except Exception:
            # En cas de panne SQL, ne pas bloquer tout le site.
            pass
        _maintenance_cache_checked_at = now
    return _maintenance_cache_value


@app.middleware("http")
async def enforce_site_maintenance(request: Request, call_next):
    path = request.url.path
    excluded = (
        path in {"/admin", "/admin-secret-123", "/health", "/favicon.svg", "/logo.svg"}
        or (path == "/" and request.query_params.get("admin_login") == "1")
        or path.startswith("/api/admin/")
        or path.startswith("/api/auth/")
    )
    if not excluded and _site_maintenance_enabled():
        message = "AlgoConvertisseur est actuellement en maintenance. Nos équipes travaillent à rétablir le service. Merci de revenir un peu plus tard."
        if path.startswith("/api/"):
            return JSONResponse({"error": message}, status_code=503, headers={"Retry-After": "300"})
        return HTMLResponse("<!doctype html><html lang=\"fr\"><meta charset=\"utf-8\"><meta name=\"viewport\" content=\"width=device-width,initial-scale=1\"><title>Maintenance — AlgoConvertisseur</title><body style=\"margin:0;min-height:100vh;display:grid;place-items:center;background:#f4f6fb;color:#202638;font:16px/1.6 system-ui,Arial,sans-serif;padding:24px\"><main style=\"max-width:560px;background:white;border:1px solid #e1e6f0;border-radius:24px;padding:36px;box-shadow:0 16px 50px #18264a12\"><img src=\"/favicon.svg\" width=\"44\" height=\"44\" alt=\"\"><h1>Nous revenons bientôt</h1><p>"+message+"</p><p style=\"color:#667085\">Merci pour ta patience.</p></main></body></html>", status_code=503, headers={"Retry-After":"300"})
    return await call_next(request)


@app.middleware("http")
async def security_headers(request, call_next):
    try:
        response = await call_next(request)
    except Exception as error:
        record_server_error(request, 500, type(error).__name__, "Erreur interne non interceptée.")
        raise
    if response.status_code >= 500:
        record_server_error(request, response.status_code, "HTTPServerError", "Le serveur a renvoyé une erreur HTTP.")
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "SAMEORIGIN"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["Permissions-Policy"] = "camera=(), microphone=(self), geolocation=()"
    if settings.environment.lower() == "production":
        response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
    return response


app.include_router(auth_router)
app.include_router(admin_router)
app.include_router(chat_router)


@app.get("/", include_in_schema=False)
@app.get("/index.html", include_in_schema=False)
def home_page():
    return FileResponse(WEB_DIR / "index.html", headers={"Cache-Control": "no-cache"})


@app.get("/admin-secret-123", include_in_schema=False)
def admin_page():
    return FileResponse(WEB_DIR / "admin.html", headers={"Cache-Control": "no-store"})

@app.get("/admin", include_in_schema=False)
def legacy_admin_page():
    # L'ancien chemin public n'expose plus la page d'administration.
    return JSONResponse({"detail": "Not found"}, status_code=404)


@app.get("/connexion", include_in_schema=False)
def login_page():
    return FileResponse(WEB_DIR / "connexion.html")

@app.get("/auth/action", include_in_schema=False)
def auth_action_page():
    return FileResponse(WEB_DIR / "auth-action.html", headers={"Cache-Control": "no-store"})


@app.get("/confidentialite", include_in_schema=False)
def privacy_page():
    return FileResponse(WEB_DIR / "confidentialite.html")


@app.get("/conditions-utilisation", include_in_schema=False)
def terms_page():
    return FileResponse(WEB_DIR / "conditions-utilisation.html")


@app.get("/robots.txt", include_in_schema=False)
def robots():
    return FileResponse(ROOT / "robots.txt", media_type="text/plain; charset=utf-8")


@app.get("/sitemap.xml", include_in_schema=False)
def sitemap():
    return FileResponse(ROOT / "sitemap.xml", media_type="application/xml")


@app.get("/logo.svg", include_in_schema=False)
def site_logo():
    return FileResponse(ROOT / "logo.svg", media_type="image/svg+xml")


@app.get("/favicon.svg", include_in_schema=False)
def site_favicon():
    return FileResponse(ROOT / "favicon.svg", media_type="image/svg+xml")


@app.get("/captures/{filename}", include_in_schema=False)
def guide_capture(filename: str):
    allowed = {
        "traducteur.svg",
        "exemples.svg",
        "guide-1-ecrire.svg",
        "guide-2-traduire.svg",
        "guide-3-resultat.svg",
        "guide-4-copier.svg",
        "guide-5-assistant.svg",
        "guide-6-parametres.svg",
    }
    if filename not in allowed:
        return JSONResponse({"error": "Fichier introuvable."}, status_code=404)
    return FileResponse(ROOT / "captures" / filename, media_type="image/svg+xml")


@app.post("/api/translate")
@limiter.limit("30/minute")
async def translate(request: Request, db: Session = Depends(get_db)):
    try:
        raw_body = await request.body()
        if not raw_body:
            return JSONResponse({"error": "La requête est vide."}, status_code=400)
        if len(raw_body) > MAX_BODY_SIZE:
            return JSONResponse({"error": "L'algorithme est trop volumineux."}, status_code=413)

        payload = json.loads(raw_body.decode("utf-8"))
        algorithm = payload.get("algorithm", "") if isinstance(payload, dict) else ""
        if not isinstance(algorithm, str) or not algorithm.strip():
            return JSONResponse(
                {"error": "Écris ou ouvre un algorithme avant de traduire."},
                status_code=400,
            )
        if len(algorithm.splitlines()) > MAX_ALGORITHM_LINES:
            return JSONResponse(
                {"error": f"L'algorithme dépasse la limite de {MAX_ALGORITHM_LINES} lignes."},
                status_code=413,
            )

        try:
            maintenance = db.get(AppSetting, "site_maintenance_mode")
        except Exception:
            db.rollback()
            maintenance = None
        if maintenance is not None and maintenance.value.lower() == "true":
            return JSONResponse({"error": "AlgoConvertisseur est temporairement en maintenance. Réessaie plus tard."}, status_code=503)
        generated_code = generate_c(algorithm)
        tracked_user = None
        if request.headers.get("authorization"):
            try:
                claims = _claims_from_request(request, require_verified=True)
                tracked_user = _sync_user(db, claims)
            except Exception:
                db.rollback()
                tracked_user = None
            if tracked_user is not None and tracked_user.verification_required:
                return JSONResponse(
                    {"detail": "Vérifie ton adresse e-mail avec le code à 6 chiffres avant de continuer."},
                    status_code=403,
                )
        from datetime import datetime, timezone
        if tracked_user is not None and tracked_user.is_active:
            tracked_user.translation_count = int(tracked_user.translation_count or 0) + 1
            tracked_user.last_seen_at = datetime.now(timezone.utc)
        try:
            db.add(AuditEvent(
                actor_user_id=tracked_user.id if tracked_user is not None else None,
                event_type="translation_completed",
                target_type="user" if tracked_user is not None else "anonymous",
                target_id=str(tracked_user.id) if tracked_user is not None else None,
                details="{}",
            ))
            db.commit()
        except Exception:
            # Analytics are best-effort; they must never break public translation.
            db.rollback()
        return {"success": True, "code": generated_code}
    except (json.JSONDecodeError, UnicodeDecodeError):
        return JSONResponse({"error": "La requête reçue est invalide."}, status_code=400)
    except ValueError as error:
        message = str(error)
        match = re.search(r"ligne\s+(\d+)", message, re.IGNORECASE)
        return JSONResponse(
            {
                "success": False,
                "error": message,
                "line": int(match.group(1)) if match else None,
            },
            status_code=422,
        )
    except Exception:
        return JSONResponse(
            {"error": "Une erreur inattendue est survenue. Réessaie ou consulte la console."},
            status_code=500,
        )



class FeedbackPayload(BaseModel):
    reason: str = Field(min_length=1, max_length=20)
    subject: str = Field(default="", max_length=80)
    message: str = Field(min_length=10, max_length=2000)
    email: str = Field(default="", max_length=320)
    algorithm: str | None = Field(default=None, max_length=12000)


@app.post("/api/feedback")
@limiter.limit("5/hour")
def submit_feedback(request: Request, payload: FeedbackPayload, db: Session = Depends(get_db)):
    """Send a validated user feedback message to the configured site mailbox."""
    if payload.reason not in {"bug", "idea", "help", "other"}:
        return JSONResponse({"detail": "La catégorie du message est invalide."}, status_code=422)
    contact_email = payload.email.strip()
    claims = None
    if request.headers.get("authorization"):
        claims = _claims_from_request(request, require_verified=False)
    if not contact_email and claims:
        contact_email = str(claims.get("email", ""))[:320]
    if contact_email and not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", contact_email):
        return JSONResponse({"detail": "Adresse e-mail invalide."}, status_code=422)
    settings = get_settings()
    categories = {"bug": "Signalement de bug", "idea": "Proposition d’idée", "help": "Demande d’aide", "other": "Autre"}
    subject = (payload.subject.strip() or categories[payload.reason])[:80]
    linked_user = None
    if claims:
        linked_user = db.scalar(select(User).where(User.firebase_uid == str(claims.get("uid", ""))))
    saved = FeedbackMessage(
        user_id=linked_user.id if linked_user else None,
        reason=payload.reason,
        subject=subject,
        message=payload.message.strip(),
        email=contact_email,
        algorithm=(payload.algorithm[:12000] if payload.algorithm and payload.reason == "bug" else None),
    )
    db.add(saved)
    db.commit()
    lines = [
        "Nouveau message depuis AlgoConvertisseur",
        "Catégorie : " + categories[payload.reason],
        "Objet : " + subject,
        "E-mail de réponse : " + (contact_email or "Non renseigné"),
        "Compte : " + (str(claims.get("email")) if claims else "Visiteur"),
        "Référence du message : " + str(saved.id),
        "",
        payload.message.strip(),
    ]
    if payload.algorithm and payload.reason == "bug":
        lines.extend(["", "Algorithme joint :", payload.algorithm[:12000]])
    text_body = "\n".join(lines)
    safe_body = html.escape(text_body).replace("\n", "<br>")
    email_sent = False
    if settings.email_from:
        try:
            send_auth_email(
                settings.email_from,
                "[AlgoConvertisseur] " + categories[payload.reason] + " — " + subject,
                text_body,
                "<div style='font-family:Arial,sans-serif;line-height:1.6'>" + safe_body + "</div>",
            )
            email_sent = True
        except Exception:
            pass
    return {
        "ok": True,
        "message": "Ton message a bien été enregistré." if not email_sent else "Ton message a bien été envoyé.",
        "email_sent": email_sent,
    }

@app.get("/api/public-examples")
def public_examples(db: Session = Depends(get_db)):
    rows = db.execute(
        select(UserExample, User).outerjoin(User, UserExample.user_id == User.id)
        .where(UserExample.is_public.is_(True))
        .order_by(UserExample.updated_at.desc(), UserExample.id.desc())
        .limit(50)
    ).all()
    return {"examples": [{
        "id": example.id,
        "title": example.title,
        "algorithm": example.algorithm,
        "author": owner.display_name if owner else None,
        "created_at": example.created_at.isoformat(),
    } for example, owner in rows]}


@app.get("/api/site-config")
def public_site_config(db: Session = Depends(get_db)):
    keys = (
        "registrations_enabled",
        "assistant_enabled",
        "maintenance_mode",
        "site_maintenance_mode",
        "announcement",
    )
    rows = db.scalars(select(AppSetting).where(AppSetting.key.in_(keys))).all()
    values = {item.key: item.value for item in rows}

    def read_bool(key: str, default: bool) -> bool:
        value = values.get(key)
        return default if value is None else value.lower() == "true"

    return JSONResponse(
        content={
            "registrations_enabled": read_bool("registrations_enabled", True),
            "assistant_enabled": read_bool("assistant_enabled", True),
            "maintenance_mode": read_bool("maintenance_mode", False),
            "site_maintenance_mode": read_bool("site_maintenance_mode", False),
            "announcement": (values.get("announcement") or "").strip(),
        },
        headers={"Cache-Control": "no-store, max-age=0"},
    )


@app.get("/health", include_in_schema=False)
def health():
    return {"status": "ok", "version": "v2-firebase-translator"}
