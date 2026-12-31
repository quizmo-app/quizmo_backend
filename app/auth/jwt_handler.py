"""JWT creation and verification."""

import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

import jwt

from app.config import Settings
from app.exceptions import AuthenticationError


def create_access_token(
    teacher_id: str,
    settings: Settings,
    expires_delta: timedelta | None = None,
    name: str | None = None,
) -> str:
    """Sign a token whose subject is the teacher's LDAP identifier.

    ``jti`` identifies the token so that logging out can revoke it (CU1.1).
    """
    lifetime = (
        expires_delta
        if expires_delta is not None
        else timedelta(minutes=settings.token_expire_minutes)
    )
    now = datetime.now(timezone.utc)
    claims: dict[str, Any] = {
        "sub": teacher_id,
        "iat": now,
        "exp": now + lifetime,
        "jti": uuid.uuid4().hex,
    }
    if name is not None:
        claims["name"] = name
    return jwt.encode(claims, settings.secret_key, algorithm=settings.jwt_algorithm)


def decode_token_claims(token: str, settings: Settings) -> dict[str, Any]:
    """Claims of a valid, unexpired token, otherwise raise ``AuthenticationError``."""
    try:
        claims: dict[str, Any] = jwt.decode(
            token,
            settings.secret_key,
            algorithms=[settings.jwt_algorithm],
            options={"require": ["exp", "sub"]},
        )
    except jwt.PyJWTError as exc:
        raise AuthenticationError() from exc
    return claims


def decode_access_token(token: str, settings: Settings) -> str:
    """Return the teacher id carried by a valid token, otherwise raise ``AuthenticationError``."""
    claims = decode_token_claims(token, settings)
    subject = claims.get("sub")
    if not isinstance(subject, str) or not subject:
        raise AuthenticationError()
    return subject
