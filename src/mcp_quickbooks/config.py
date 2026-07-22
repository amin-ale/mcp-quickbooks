from __future__ import annotations

from pathlib import Path
from typing import Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

Environment = Literal["sandbox", "production"]

DISCOVERY = {
    "sandbox": {
        "authorization_endpoint": "https://appcenter.intuit.com/connect/oauth2",
        "token_endpoint": "https://oauth.platform.intuit.com/oauth2/v1/tokens/bearer",
        "revocation_endpoint": "https://developer.api.intuit.com/v2/oauth2/tokens/revoke",
        "api_base_url": "https://sandbox-quickbooks.api.intuit.com",
    },
    "production": {
        "authorization_endpoint": "https://appcenter.intuit.com/connect/oauth2",
        "token_endpoint": "https://oauth.platform.intuit.com/oauth2/v1/tokens/bearer",
        "revocation_endpoint": "https://developer.api.intuit.com/v2/oauth2/tokens/revoke",
        "api_base_url": "https://quickbooks.api.intuit.com",
    },
}

ACCOUNTING_SCOPE = "com.intuit.quickbooks.accounting"
PAYMENT_SCOPE = "com.intuit.quickbooks.payment"
KNOWN_SCOPES = {
    ACCOUNTING_SCOPE,
    PAYMENT_SCOPE,
    "openid",
    "profile",
    "email",
    "phone",
    "address",
}


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="QBO_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    client_id: str = ""
    client_secret: str = ""
    redirect_uri: str = "http://localhost:8765/callback"
    environment: Environment = "sandbox"
    realm_id: str = ""
    scopes: str = ACCOUNTING_SCOPE
    minor_version: str = "70"

    token_path: Path = Path(".qbo_tokens.json")
    token_refresh_leeway_seconds: int = 120

    requests_per_minute: int = 450
    requests_per_second: int = 8
    max_retries: int = 4
    backoff_base_seconds: float = 0.5
    backoff_max_seconds: float = 20.0

    http_host: str = "127.0.0.1"
    http_port: int = 8000
    http_json_response: bool = False

    callback_host: str = "localhost"
    callback_port: int = 8765

    @field_validator("scopes")
    @classmethod
    def _validate_scopes(cls, value: str) -> str:
        requested = [s.strip() for s in value.split() if s.strip()]
        if not requested:
            raise ValueError("at least one scope is required")
        unknown = [s for s in requested if s not in KNOWN_SCOPES]
        if unknown:
            raise ValueError(f"unknown QuickBooks scope(s): {', '.join(unknown)}")
        return " ".join(requested)

    @property
    def scope_list(self) -> list[str]:
        return self.scopes.split()

    @property
    def endpoints(self) -> dict[str, str]:
        return DISCOVERY[self.environment]

    @property
    def api_base_url(self) -> str:
        return self.endpoints["api_base_url"]

    def company_url(self, path: str) -> str:
        return f"{self.api_base_url}/v3/company/{self.realm_id}/{path.lstrip('/')}"


def load_settings(**overrides: object) -> Settings:
    return Settings(**overrides)
