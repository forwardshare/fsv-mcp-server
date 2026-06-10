"""
Application Configuration Module.

Type-safe environment variable management via Pydantic BaseSettings.
"""

from functools import lru_cache
from pathlib import Path
from typing import Literal
from urllib.parse import quote_plus

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    """Application settings loaded from environment variables."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=True,
        extra="ignore",
    )

    # Application
    APP_NAME: str = Field(default="FSV MCP Server")
    APP_VERSION: str = Field(default="0.1.0")
    ENVIRONMENT: Literal["development", "staging", "production"] = Field(default="development")
    DEBUG: bool = Field(default=False)
    LOG_LEVEL: str = Field(default="INFO")

    # Auth
    AUTH_ADMIN_PASSWORD: str = Field(default="admin")
    JWT_SECRET_KEY: str = Field(default="change-me-in-production")
    ACCESS_TOKEN_EXPIRE_DAYS: int = Field(default=30)

    # Server
    HOST: str = Field(default="0.0.0.0")
    PORT: int = Field(default=8000)

    # Database — PostgreSQL
    POSTGRES_SERVER: str = Field(default="localhost:5432")
    POSTGRES_USER: str = Field(default="postgres")
    POSTGRES_PASSWORD: str = Field(default="postgres")
    POSTGRES_DB: str = Field(default="fsv_mcp_server")
    SQLALCHEMY_DATABASE_URI: str | None = Field(default=None)

    # FSV Docs MCP — sources
    FSV_DRIVE_FOLDER_ID: str = Field(default="1aS9HncHnrCWGDqb87GH6tSU-4sVY72bZ")
    GOOGLE_CLIENT_SECRETS_PATH: str = Field(default=str(PROJECT_ROOT / "credentials.json"))
    FSV_SEARCH_K: int = Field(default=4)

    # FSV Docs MCP — vectorstore + embeddings (demo-parity retrieval)
    OPENAI_API_KEY: str | None = Field(default=None)
    EMBEDDING_MODEL: str = Field(default="text-embedding-3-large")
    FSV_VECTORSTORE_PATH: str = Field(default=str(PROJECT_ROOT / "data" / "fsv_vectorstore.parquet"))
    FSV_CHUNK_SIZE: int = Field(default=8000)
    FSV_CHUNK_OVERLAP: int = Field(default=500)

    # FSV Docs MCP — cache (per §4.3 + §4.1 v1a/v1b split)
    FSV_CACHE_BACKEND: Literal["sqlite", "redis"] = Field(default="sqlite")
    FSV_CACHE_SQLITE_PATH: str = Field(default=str(PROJECT_ROOT / "data" / "fsv_cache.sqlite"))
    FSV_CACHE_REDIS_URL: str = Field(default="redis://localhost:6379/0")
    FSV_CACHE_TTL_SECONDS: int = Field(default=900)
    FSV_POLICY_VERSION: str = Field(default="v0")

    # Observability — Sentry + OTel (per §4.6)
    SENTRY_DSN: str | None = Field(default=None)
    SENTRY_TRACES_SAMPLE_RATE: float = Field(default=1.0)
    OTEL_SERVICE_NAME: str = Field(default="fsv-context-mcp")
    OTEL_EXPORTER_OTLP_ENDPOINT: str | None = Field(default=None)
    OTEL_EXPORTER_OTLP_HEADERS: str | None = Field(default=None)

    @model_validator(mode="after")
    def assemble_db_uri(self) -> "Settings":
        if not self.SQLALCHEMY_DATABASE_URI:
            self.SQLALCHEMY_DATABASE_URI = (
                f"postgresql://{quote_plus(self.POSTGRES_USER)}:{quote_plus(self.POSTGRES_PASSWORD)}"
                f"@{self.POSTGRES_SERVER}/{self.POSTGRES_DB}"
            )
        return self


@lru_cache
def get_settings() -> Settings:
    """Return cached application settings."""
    return Settings()
