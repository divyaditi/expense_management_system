"""Define environment settings and the finance write gate."""

from datetime import date
from pathlib import Path
from typing import Annotated, Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    HttpUrl,
    SecretStr,
    StringConstraints,
    field_validator,
    model_validator,
)
from pydantic_settings import BaseSettings, SettingsConfigDict

Environment = Literal["local", "staging", "production"]
NonBlank = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1)
]
MAX_MONEY_SCALE = 30
MAX_MONEY_INTEGER_DIGITS = 19


class DatabaseSettings(BaseModel):
    """Hold a single environment's MySQL credentials and trust settings."""

    model_config = ConfigDict(hide_input_in_errors=True, frozen=True)

    host: NonBlank
    port: int = Field(default=3306, ge=1, le=65535)
    name: NonBlank
    user: NonBlank
    password: SecretStr = Field(min_length=1)
    tls_ca_file: Path | None = None
    read_timeout: int = Field(default=30, ge=1, le=3600)
    write_timeout: int = Field(default=30, ge=1, le=3600)


class FinanceSettings(BaseModel):
    """Require explicit, approved reporting settings without defaults."""

    model_config = ConfigDict(hide_input_in_errors=True, frozen=True)

    currency: str = Field(pattern=r"^[A-Z]{3}$")
    precision: int = Field(ge=0, le=MAX_MONEY_SCALE)
    calendar: Literal["calendar_month"]
    timezone: NonBlank
    cutover_date: date

    @field_validator("timezone")
    @classmethod
    def validate_timezone(cls, value: str) -> str:
        """Accept only resolvable IANA time zone names."""
        try:
            ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError):
            raise ValueError("A valid IANA time zone is required.") from None
        return value


class IdentityEmailSettings(BaseModel):
    """Configure the approved managed email gateway and link policy."""

    model_config = ConfigDict(hide_input_in_errors=True, frozen=True)

    endpoint: HttpUrl
    api_key: SecretStr = Field(min_length=1)
    verified_sender: str = Field(
        min_length=3, max_length=254, pattern=r"^[^\s@]+@[^\s@]+$"
    )
    timeout_seconds: float = Field(gt=0, le=30)
    reset_database_timeout_seconds: float = Field(default=2, gt=0, le=30)
    invitation_ttl_seconds: int = Field(gt=0, le=2_147_483_647)
    reset_ttl_seconds: int = Field(gt=0, le=2_147_483_647)
    minimum_password_length: int = Field(ge=1, le=4096)

    @field_validator("endpoint")
    @classmethod
    def validate_endpoint(cls, value: HttpUrl) -> HttpUrl:
        """Require a TLS endpoint without embedded credentials or secrets."""
        if (
            value.scheme != "https"
            or value.username is not None
            or value.password is not None
            or value.query is not None
            or value.fragment is not None
        ):
            raise ValueError("Email requires a credential-free HTTPS URL.")
        return value


class IdentitySettings(BaseModel):
    """Hold operator-approved session settings for one HTTPS origin."""

    model_config = ConfigDict(hide_input_in_errors=True, frozen=True)

    origin: HttpUrl
    signing_key: SecretStr = Field(min_length=32)
    session_ttl_seconds: int = Field(gt=0, le=2_147_483_647)
    email: IdentityEmailSettings | None = None

    @field_validator("origin")
    @classmethod
    def validate_origin(cls, value: HttpUrl) -> HttpUrl:
        """Require an HTTPS origin, not an arbitrary URL."""
        if (
            value.scheme != "https"
            or value.path != "/"
            or value.username is not None
            or value.password is not None
            or value.query is not None
            or value.fragment is not None
        ):
            raise ValueError("Identity requires a bare HTTPS origin.")
        return value

    @property
    def browser_origin(self) -> str:
        """Return the serialized origin that browser requests use."""
        return str(self.origin).removesuffix("/")


class Settings(BaseSettings):
    """Read server settings from environment variables."""

    model_config = SettingsConfigDict(
        env_prefix="EXPENSE_",
        env_nested_delimiter="__",
        hide_input_in_errors=True,
        frozen=True,
    )

    environment: Environment = "local"
    database: DatabaseSettings | None = None
    pool_size: int = Field(default=5, ge=1, le=20)
    pool_timeout: float = Field(default=5, gt=0, le=30)
    docs_enabled: bool = False
    identity: IdentitySettings | None = None
    finance: FinanceSettings | None = None
    finance_writes_enabled: bool = False
    audit_reviewer_roles: frozenset[Literal["owner", "staff"]] = frozenset()

    @model_validator(mode="after")
    def validate_boundaries(self) -> "Settings":
        """Reject incomplete managed or write-enabled configurations."""
        require_managed_database(self.environment, self.database)
        if self.finance_writes_enabled and (
            self.finance is None or self.database is None
        ):
            raise ValueError(
                "Finance writes require business and database settings."
            )
        return self


def require_managed_database(
    environment: Environment, database: DatabaseSettings | None
) -> None:
    """Require a MySQL trust root in managed environments."""
    if environment != "local" and (
        database is None or database.tls_ca_file is None
    ):
        raise ValueError("Managed environments require MySQL with TLS.")
