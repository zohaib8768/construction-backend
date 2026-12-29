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
    # Project agent (native tool-calling loop). Model defaults to ai_model.
    agent_model: str | None = Field(default=None, pattern=r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")
    # "off" sends no reasoning parameter (for non-reasoning models).
    agent_reasoning_effort: Literal["none", "minimal", "low", "medium", "high", "off"] = "low"
    agent_max_iterations: int = Field(default=24, ge=2, le=60)
    agent_turn_seconds: int = Field(default=170, ge=30, le=600)
    agent_max_output_tokens: int = Field(default=8000, ge=512, le=64000)
    agent_tool_output_chars: int = Field(default=24000, ge=2000, le=200000)
    agent_history_chars: int = Field(default=240000, ge=20000, le=2000000)
    agent_turns_per_user_minute: int = Field(default=20, ge=1, le=600)
    # OpenAI's hosted web search for public information (prices, standards, products).
    agent_web_search: bool = True
    # Concurrent model calls across the whole deployment (not one global lock).
    ai_max_concurrency: int = Field(default=8, ge=1, le=256)

    @property
    def origins(self) -> list[str]:
        return [origin.strip() for origin in self.allowed_origins.split(",")]


@lru_cache
def get_settings() -> Settings:
    return Settings()
