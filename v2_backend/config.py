from functools import lru_cache

from pydantic import SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="ALGO_", extra="ignore")

    environment: str = "development"
    database_url: str = "sqlite:///./algoconvertisseur_v2.db"
    allowed_hosts: str = "algoconvertisseur-v2.onrender.com"
    session_secret: SecretStr | None = None
    google_client_id: str | None = None
    google_client_secret: SecretStr | None = None
    google_redirect_uri: str | None = None
    gemini_api_key: SecretStr | None = None
    groq_api_key: SecretStr | None = None
    openrouter_api_key: SecretStr | None = None

    @property
    def trusted_hosts(self) -> list[str]:
        hosts = [host.strip() for host in self.allowed_hosts.split(",") if host.strip()]
        return hosts or ["algoconvertisseur-v2.onrender.com"]

    @model_validator(mode="after")
    def require_production_secrets(self):
        if self.environment.lower() == "production":
            required = {
                "ALGO_SESSION_SECRET": self.session_secret,
                "ALGO_DATABASE_URL": self.database_url if self.database_url.startswith("postgresql") else None,
            }
            missing = [name for name, value in required.items() if not value]
            if missing:
                raise ValueError("Configuration de production incomplète : " + ", ".join(missing))
            if "*" in self.trusted_hosts:
                raise ValueError("ALGO_ALLOWED_HOSTS ne peut pas contenir '*' en production.")
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
