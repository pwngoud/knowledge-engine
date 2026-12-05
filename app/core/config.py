import re
from functools import lru_cache
from typing import Annotated, Literal

from pydantic import Field, SecretStr, StringConstraints, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

DEFAULT_TENANT = "default"
TenantId = Annotated[str, StringConstraints(pattern=r"^[a-z0-9][a-z0-9_-]{0,62}$")]


class Settings(BaseSettings):
    app_name: str = "KnowledgeEngine"
    app_env: Literal["development", "testing", "production"] = "development"

    database_url: SecretStr | None = None
    openai_api_key: SecretStr = SecretStr("")
    openai_answer_model: str = "gpt-4.1-mini"
    tenant_api_keys: dict[TenantId, SecretStr] = Field(default_factory=dict)

    model_config = SettingsConfigDict(env_file=".env", extra="ignore", hide_input_in_errors=True)

    @field_validator("tenant_api_keys")
    @classmethod
    def validate_tenant_keys(cls, keys: dict[str, SecretStr]) -> dict[str, SecretStr]:
        values = [key.get_secret_value() for key in keys.values()]
        if any(not re.fullmatch(r"[A-Za-z0-9_-]{32,}", value) for value in values):
            raise ValueError("Tenant API keys must have at least 32 URL-safe characters")
        if len(values) != len(set(values)):
            raise ValueError("Each tenant requires its own API key")
        return keys


@lru_cache
def get_settings() -> Settings:
    return Settings()
