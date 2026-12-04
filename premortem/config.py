from dataclasses import dataclass
from os import environ
from pathlib import Path
from urllib.parse import urlsplit


def load_env() -> None:
    path = Path(".env")
    if path.is_file():
        for line in path.read_text().splitlines():
            key, sep, value = line.strip().partition("=")
            if sep and key.isidentifier():
                environ.setdefault(key, value.strip().strip('"').strip("'"))


@dataclass(frozen=True)
class Settings:
    database: str
    origin: str
    environment: str
    provider: str
    ai_url: str
    ai_key: str
    model: str
    ai_timeout: float
    billing: str
    share_days: int = 7
    ai_cost_input: float = 0
    ai_cost_output: float = 0

    @property
    def secure(self) -> bool:
        return self.origin.startswith("https://")

    @classmethod
    def load(cls) -> "Settings":
        load_env()
        settings = cls(
            environ.get("DATABASE_PATH", "data/premortem.sqlite3"),
            environ.get("APP_ORIGIN", "http://127.0.0.1:8000").rstrip("/"),
            environ.get("APP_ENV", "development"),
            environ.get("AI_PROVIDER", "mock"),
            environ.get("AI_BASE_URL", "https://api.openai.com/v1").rstrip("/"),
            environ.get("AI_API_KEY", ""), environ.get("AI_MODEL", ""),
            float(environ.get("AI_TIMEOUT_SECONDS", "20")),
            environ.get("BILLING_PROVIDER", "disabled"),
            ai_cost_input=float(environ.get("AI_INPUT_USD_PER_MILLION", "0")),
            ai_cost_output=float(environ.get("AI_OUTPUT_USD_PER_MILLION", "0")),
        )
        if settings.environment not in {"development", "test", "production"}:
            raise ValueError("Invalid APP_ENV")
        if settings.provider not in {"mock", "openai", "ollama"}:
            raise ValueError("Invalid AI_PROVIDER")
        url = urlsplit(settings.ai_url)
        origin = urlsplit(settings.origin)
        if origin.scheme not in {"http", "https"} or not origin.hostname or origin.username or origin.path or origin.query or origin.fragment:
            raise ValueError("APP_ORIGIN must be an origin without a path")
        if settings.provider != "mock" and (
            not settings.model or url.username or url.query or url.fragment or not url.hostname
            or (url.scheme != "https" and not (
                settings.provider == "ollama" and url.scheme == "http"
                and url.hostname in {"localhost", "127.0.0.1", "::1"}
            ))
            or (settings.provider == "openai" and not settings.ai_key)
        ):
            raise ValueError("Invalid AI provider configuration")
        if settings.billing not in {"disabled", "mock"}:
            raise ValueError("Invalid BILLING_PROVIDER")
        if not 1 <= settings.ai_timeout <= 90:
            raise ValueError("AI_TIMEOUT_SECONDS must be between 1 and 90")
        if settings.environment == "production" and (not settings.secure or settings.provider == "mock" or settings.billing == "mock"):
            raise ValueError("Production requires HTTPS and a real AI provider; test billing is disabled")
        return settings
