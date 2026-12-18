from fastapi import FastAPI
from fastapi.middleware.trustedhost import TrustedHostMiddleware

from .config import get_settings

settings = get_settings()
app = FastAPI(
    title="AlgoConvertisseur V2 API",
    docs_url=None if settings.environment == "production" else "/docs",
    redoc_url=None,
)

app.add_middleware(
    TrustedHostMiddleware,
    allowed_hosts=["*"] if settings.environment != "production" else ["algoconvertisseur.onrender.com"],
)


@app.get("/health", include_in_schema=False)
def health():
    return {"status": "ok", "version": "v2-foundation"}
