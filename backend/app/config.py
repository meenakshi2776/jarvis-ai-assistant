"""Runtime configuration. Every value comes from the environment or a local .env file."""

from functools import lru_cache
from pathlib import Path

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

INSECURE_SECRET = "development-only-secret-change-me-0123456789"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=(".env", "../.env"), extra="ignore")

    environment: str = "development"  # development | test | production
    secret_key: str = INSECURE_SECRET
    # Encrypts OAuth tokens and user-supplied API keys. Derived from SECRET_KEY when empty.
    encryption_key: str = ""
    database_url: str = "sqlite:///./jarvis.db"
    public_url: str = "http://localhost:5173"
    cors_origins: str = "http://localhost:5173,http://localhost:8081"
    web_dist: str = str(Path(__file__).resolve().parents[2] / "web" / "dist")
    # Header in which the hosting proxy puts the caller's address, e.g. cf-connecting-ip on Render.
    # Leave empty when the service is reached directly: callers could forge the header.
    client_ip_header: str = ""

    access_token_minutes: int = 15
    refresh_token_days: int = 30

    admin_email: str = ""
    admin_password: str = ""

    # Shared language model. Users may also add a key of their own.
    llm_provider: str = ""  # openai | groq | gemini | openrouter | anthropic | custom
    llm_api_key: str = ""
    llm_model: str = ""
    # Answers messages with photos. Leave empty to turn photos off for the shared model.
    llm_vision_model: str = ""
    llm_base_url: str = ""  # only read when LLM_PROVIDER=custom
    llm_timeout_seconds: float = 60
    # The largest request to send, in estimated tokens. Free plans often accept only 8000 a minute,
    # and the answer needs room too. Raise it on a paid plan for better work with long documents.
    llm_request_tokens: int = 6000

    # Speech to text: an OpenAI-compatible transcription API, or a local faster-whisper model.
    stt_provider: str = ""  # openai | groq | local
    stt_api_key: str = ""
    stt_model: str = ""

    tavily_api_key: str = ""

    google_client_id: str = ""
    google_client_secret: str = ""

    email_provider: str = ""  # resend | smtp
    email_from: str = ""
    resend_api_key: str = ""
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_username: str = ""
    smtp_password: str = ""

    vapid_public_key: str = ""
    vapid_private_key: str = ""
    vapid_subject: str = ""

    # Lets an outside scheduler wake the service and deliver due reminders.
    tick_secret: str = ""

    daily_message_limit: int = 100
    registrations_per_hour: int = 20  # from one address
    max_upload_mb: int = 10
    max_storage_mb: int = 50

    @property
    def is_production(self) -> bool:
        return self.environment == "production"

    @property
    def sqlalchemy_url(self) -> str:
        url = self.database_url
        for prefix in ("postgres://", "postgresql://"):
            if url.startswith(prefix):
                return "postgresql+psycopg://" + url[len(prefix) :]
        return url

    @property
    def email_enabled(self) -> bool:
        ready = {"resend": self.resend_api_key, "smtp": self.smtp_host}.get(self.email_provider)
        return bool(ready and self.email_from)

    @property
    def google_enabled(self) -> bool:
        return bool(self.google_client_id and self.google_client_secret)

    @property
    def push_enabled(self) -> bool:
        return bool(self.vapid_public_key and self.vapid_private_key and self.vapid_subject)

    @model_validator(mode="after")
    def _production_checks(self):
        if self.is_production:
            if self.secret_key == INSECURE_SECRET or len(self.secret_key) < 32:
                raise ValueError("SECRET_KEY must be a random value of at least 32 characters")
            if not self.public_url.startswith("https://"):
                raise ValueError("PUBLIC_URL must use https in production")
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
