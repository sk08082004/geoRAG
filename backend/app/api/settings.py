from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.environment import ENV_PATH


class Settings(BaseSettings):
    app_name: str = "geoRAG API"
    app_env: str = "development"
    frontend_origin: str = "http://localhost:3000"
    evidence_relevance_shadow_threshold: float = Field(
        default=0.10,
        ge=0.0,
        le=1.0,
    )

    model_config = SettingsConfigDict(
        env_file=str(ENV_PATH),
        extra="ignore",
    )


settings = Settings()


def get_settings() -> Settings:
    return settings
