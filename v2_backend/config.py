from functools import lru_cache

from pydantic import SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="ALGO_", extra="ignore")

    environment: str = "development"
    database_url: str = "sqlite:///./algoconvertisseur_v2.db"
    allowed_hosts: str = "algoconvertisseur-v2.onrender.com"
    public_base_url: str = "http://localhost:8000"
    admin_email: str | None = None
    session_secret: SecretStr | None = None

    # Firebase Admin credentials stay exclusively on the server.
    firebase_project_id: str | None = None
    firebase_service_account_json: SecretStr | None = None
    firebase_service_account_path: str | None = None

    # Brevo transactional email. The sender address must be verified in Brevo.
    brevo_api_key: SecretStr | None = None
    email_from: str | None = None
    email_from_name: str = "AlgoConvertisseur"

    # Legacy SMTP settings are retained temporarily for a safe transition.
    smtp_host: str | None = None
    smtp_port: int = 587
    smtp_username: str | None = None
    smtp_password: SecretStr | None = None

    # AI provider secrets.
    gemini_api_key: SecretStr | None = None
    groq_api_key: SecretStr | None = None
    openrouter_api_key: SecretStr | None = None
    gemini_model: str = "gemini-3.8-flash"
    groq_model: str = "openai/gpt-oss-120b"
    openrouter_model: str = "google/gemma-4-26b-a4b-it:free"

    @property
    def trusted_hosts(self) -> list[str]:
        hosts = [host.strip() for host in self.allowed_hosts.split(",") if host.strip()]
        return hosts or ["algoconvertisseur-v2.onrender.com"]

    @model_validator(mode="after")
    def require_production_secrets(self):
        if self.environment.lower() == "production":
            required = {
                "ALGO_DATABASE_URL": self.database_url if self.database_url.startswith("postgresql") else None,
                "ALGO_FIREBASE_PROJECT_ID": self.firebase_project_id,
                "ALGO_FIREBASE_SERVICE_ACCOUNT_JSON_OR_PATH": (
                    self.firebase_service_account_json or self.firebase_service_account_path
                ),
                "ALGO_BREVO_API_KEY": self.brevo_api_key,
                "ALGO_EMAIL_FROM": self.email_from,
                "ALGO_PUBLIC_BASE_URL": self.public_base_url if self.public_base_url.startswith("https://") else None,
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
