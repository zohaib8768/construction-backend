from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")
    database_url: str = "postgresql+asyncpg://construction:construction@postgres/construction"
    redis_url: str = "redis://redis:6379/0"
    media_root: Path = Path("/app/data/media")
    app_secret_key: str = Field(min_length=32)
    allowed_origins: str = "http://localhost:3000,http://localhost:8000"
    cookie_secure: bool = False  # Local HTTP only; enable for HTTPS.
    session_hours: int = Field(default=24, ge=1, le=168)
    max_upload_bytes: int = Field(default=10485760, ge=1, le=104857600)
    ifc_job_lease_seconds: int = Field(default=240, ge=180, le=600)
    ai_enabled: bool = False
    ai_provider: Literal["openai", "ollama"] = "openai"
    ai_model: str = Field(default="gpt-5.4-mini", pattern=r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")
    openai_api_key: SecretStr = Field(default=SecretStr(""), repr=False)
    # Used only by the explicitly selected local provider.
    ai_endpoint: Literal["http://ollama:11434"] = "http://ollama:11434"
    ai_model_digest: str = Field(
        default="8f68893c685c3ddff2aa3fffce2aa60a30bb2da65ca488b61fff134a4d1730e7",
        pattern=r"^[a-f0-9]{64}$",
    )

    @property
    def origins(self) -> list[str]:
        return [origin.strip() for origin in self.allowed_origins.split(",")]


@lru_cache
def get_settings() -> Settings:
    return Settings()
