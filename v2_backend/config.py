from functools import lru_cache
from pydantic import SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="ALGO_", extra="ignore")

    environment: str = "development"
    database_url: str = "sqlite:///./algoconvertisseur_v2.db"
    session_secret: SecretStr | None = None
    google_client_id: str | None = None
    google_client_secret: SecretStr | None = None
    google_redirect_uri: str | None = None
    gemini_api_key: SecretStr | None = None
    groq_api_key: SecretStr | None = None
    openrouter_api_key: SecretStr | None = None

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
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
