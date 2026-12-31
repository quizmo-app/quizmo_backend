"""Application settings."""

import os
import secrets
from pathlib import Path
from typing import Self

from pydantic import BaseModel, ConfigDict, Field

_ENV_MAPPING = {
    "QUIZMO_SECRET_KEY": "secret_key",
    "QUIZMO_DATABASE_PATH": "database_path",
    "QUIZMO_STORAGE_DIR": "storage_dir",
    "QUIZMO_UTILISATEUR_DEV": "utilisateur_dev",
    "QUIZMO_LDAP_HOST": "ldap_host",
    "QUIZMO_LDAP_PORT": "ldap_port",
    "QUIZMO_LDAP_BASE_DN": "ldap_base_dn",
    "QUIZMO_LDAP_USE_TLS": "ldap_use_tls",
}


class Settings(BaseModel):
    """Immutable runtime configuration (secrets come from the environment, never from code)."""

    model_config = ConfigDict(frozen=True)

    secret_key: str = Field(default_factory=lambda: secrets.token_urlsafe(48), min_length=32)
    jwt_algorithm: str = "HS256"
    token_expire_minutes: int = Field(default=60, gt=0)
    database_path: Path = Path("data/quizmo.db")
    storage_dir: Path = Path("storage")
    allowed_origins: tuple[str, ...] = ("http://localhost:5173",)
    # Development only: a request with no Authorization header and no session cookie is
    # treated as this teacher (the front-end does not send a token yet).
    utilisateur_dev: str | None = None
    # CU1.1: IUT directory. Without a host, every login answers 503 LDAP_INDISPONIBLE.
    ldap_host: str | None = None
    ldap_port: int = Field(default=389, gt=0)
    ldap_base_dn: str = "ou=utilisateurs,o=iut.univ-paris8.fr"
    ldap_use_tls: bool = False  # STARTTLS: mandatory in production
    ldap_timeout_seconds: float = Field(default=5.0, gt=0)
    # Brute-force protection: this many failures within the window block the login for it.
    login_max_echecs: int = Field(default=5, gt=0)
    login_blocage_minutes: int = Field(default=10, gt=0)

    @classmethod
    def from_env(cls) -> Self:
        """Build the settings from ``QUIZMO_*`` environment variables."""
        values = {
            field: os.environ[variable]
            for variable, field in _ENV_MAPPING.items()
            if os.environ.get(variable)
        }
        return cls(**values)
