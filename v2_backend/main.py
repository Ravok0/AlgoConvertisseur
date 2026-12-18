from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import FileResponse
from slowapi import _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded
from starlette.middleware.sessions import SessionMiddleware

from .auth import router as auth_router
from .config import get_settings
from .limits import limiter

settings = get_settings()
session_secret = (
    settings.session_secret.get_secret_value()
    if settings.session_secret
    else "development-only-secret-change-before-deploy"
)
app = FastAPI(
    title="AlgoConvertisseur V2 API",
    docs_url=None if settings.environment == "production" else "/docs",
    redoc_url=None,
)
app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)
app.add_middleware(
    SessionMiddleware,
    secret_key=session_secret,
    same_site="lax",
    https_only=settings.environment.lower() == "production",
)
app.add_middleware(
    TrustedHostMiddleware,
    allowed_hosts=["*"] if settings.environment != "production" else ["algoconvertisseur.onrender.com"],
)


@app.middleware("http")
async def security_headers(request, call_next):
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
    response.headers["Content-Security-Policy"] = "default-src 'self'; base-uri 'self'; frame-ancestors 'none'; form-action 'self'; object-src 'none'"
    if settings.environment.lower() == "production":
        response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
    return response


app.include_router(auth_router)
ROOT = Path(__file__).resolve().parent.parent


@app.get("/connexion", include_in_schema=False)
def login_page():
    return FileResponse(ROOT / "interface" / "connexion.html")


@app.get("/logo.svg", include_in_schema=False)
def site_logo():
    return FileResponse(ROOT / "logo.svg", media_type="image/svg+xml")


@app.get("/favicon.svg", include_in_schema=False)
def site_favicon():
    return FileResponse(ROOT / "favicon.svg", media_type="image/svg+xml")


@app.get("/health", include_in_schema=False)
def health():
    return {"status": "ok", "version": "v2-auth-google"}
