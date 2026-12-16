"""Configuration for a single local workspace."""

from typing import Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import Field, HttpUrl, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from ledger.fx import is_supported_currency, supported_currencies_text


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_ignore_empty=True, extra="ignore")

    database_url: str = "postgresql://ledger:ledger@127.0.0.1:5432/ledger"
    currency: str = Field(default="USD", pattern=r"^[A-Z]{3}$")
    # IANA zone whose calendar date is "today" for billing and default periods.
    ledger_timezone: str = "UTC"
    s3_endpoint_url: HttpUrl = HttpUrl("http://127.0.0.1:4566")
    s3_bucket: str = "budget-ledger"
    aws_access_key_id: str = "test"
    aws_secret_access_key: str = "test"
    aws_region: str = "us-east-1"

    ollama_url: str = "http://127.0.0.1:11434"
    llm_provider: Literal["cerebras", "ollama", "openai", "anthropic", "fixture"] = "ollama"
    llm_model: str | None = None
    cerebras_api_key: SecretStr | None = None
    cerebras_base_url: str = "https://api.cerebras.ai/v1"
    cerebras_max_tokens: int = Field(default=1_500_000, ge=1)
    # Cumulative token ceiling for the other hosted providers; unset meters without a cap.
    llm_max_tokens: int | None = Field(default=None, ge=1)
    openai_api_key: SecretStr | None = None
    anthropic_api_key: SecretStr | None = None
    embedding_model: str = "embeddinggemma"
    circuit_breaker_failure_threshold: int = Field(default=4, ge=1)
    circuit_breaker_recovery_seconds: float = Field(default=45.0, ge=0.0)

    langfuse_public_key: SecretStr | None = None
    langfuse_secret_key: SecretStr | None = None
    langfuse_base_url: str = "https://cloud.langfuse.com"

    require_auth: bool = True
    cookie_secure: bool | None = None
    allow_signup: bool = True
    allow_guest: bool = True
    expose_openapi: bool = False
    rate_limit_enabled: bool = True
    allowed_origins: str = ""
    trusted_proxy_ips: str = ""

    @field_validator("currency", mode="before")
    @classmethod
    def normalize_currency(cls, value: object) -> object:
        if isinstance(value, str):
            return value.strip().upper()
        return value

    @field_validator("currency")
    @classmethod
    def validate_supported_currency(cls, value: str) -> str:
        if not is_supported_currency(value):
            raise ValueError(
                f"Unsupported currency: {value}. Supported currencies: {supported_currencies_text()}."
            )
        return value

    @field_validator("ledger_timezone")
    @classmethod
    def validate_ledger_timezone(cls, value: str) -> str:
        name = value.strip()
        if name.upper() == "UTC":
            return "UTC"
        try:
            ZoneInfo(name)
        except (ZoneInfoNotFoundError, ValueError) as exc:
            raise ValueError(f"Unknown IANA timezone: {name}.") from exc
        return name

    @model_validator(mode="after")
    def resolve_default_provider(self) -> "Settings":
        if "llm_provider" not in self.model_fields_set and self.cerebras_api_key is not None:
            if self.cerebras_api_key.get_secret_value().strip():
                self.llm_provider = "cerebras"
        if self.llm_provider == "fixture":
            if "require_auth" not in self.model_fields_set:
                self.require_auth = False
            if "rate_limit_enabled" not in self.model_fields_set:
                self.rate_limit_enabled = False
        return self
