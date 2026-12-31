"""Business rules of CU1.1: log a teacher in through the IUT directory, log out."""

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

from app.auth.jwt_handler import create_access_token, decode_token_claims
from app.auth.ldap_client import LdapClient
from app.auth.repository import AuthRepository
from app.auth.schemas import EnseignantConnecte, LoginRequest, LoginResponse
from app.config import Settings
from app.database import transaction
from app.exceptions import (
    AccessDeniedError,
    AuthenticationError,
    DatabaseUnavailableError,
    InternalStorageError,
    InvalidCredentialsError,
    TooManyAttemptsError,
    ValidationFailedError,
)

MSG_INVALIDE = "Saisissez votre identifiant et votre mot de passe."
MSG_RESERVE = "L'espace enseignant est réservé aux enseignants de l'IUT."


@contextmanager
def _base_disponible() -> Iterator[None]:
    try:
        yield
    except (sqlite3.Error, InternalStorageError) as exc:
        raise DatabaseUnavailableError() from exc


class AuthService:
    """Login (LDAP bind, temporary block after repeated failures) and token revocation."""

    def __init__(
        self, connection: sqlite3.Connection, settings: Settings, ldap: LdapClient
    ) -> None:
        self._conn = connection
        self._settings = settings
        self._ldap = ldap
        self._repo = AuthRepository(connection)

    def authentifier(self, payload: LoginRequest) -> LoginResponse:
        """Steps 3 to 5: block check (429), LDAP bind (401, 503), then a session token.

        A wrong password and an unknown identifier get the same 401 and both count as a
        failure. A student account is refused (403) without counting a failure.
        """
        details = payload.valider()
        if details:
            raise ValidationFailedError(details, message=MSG_INVALIDE)
        assert payload.identifiant is not None and payload.mot_de_passe is not None
        identifiant = payload.identifiant.strip()
        cle = identifiant.lower()
        maintenant = datetime.now(timezone.utc)

        with _base_disponible():
            bloque_jusqua = self._repo.bloque_jusqua(cle)
        if bloque_jusqua is not None and bloque_jusqua > maintenant:
            raise TooManyAttemptsError(int((bloque_jusqua - maintenant).total_seconds()) + 1)

        utilisateur = self._ldap.authentifier(identifiant, payload.mot_de_passe)
        if utilisateur is None:
            with _base_disponible(), transaction(self._conn):
                self._repo.enregistrer_echec(
                    cle,
                    maintenant,
                    self._settings.login_max_echecs,
                    timedelta(minutes=self._settings.login_blocage_minutes),
                )
            raise InvalidCredentialsError()

        with _base_disponible(), transaction(self._conn):
            self._repo.reinitialiser(cle)
        if utilisateur.user_type != "enseignant":
            raise AccessDeniedError(MSG_RESERVE)

        jeton = create_access_token(utilisateur.uid, self._settings, name=utilisateur.nom)
        expire_a = datetime.fromtimestamp(
            decode_token_claims(jeton, self._settings)["exp"], timezone.utc
        )
        return LoginResponse(
            jeton_session=jeton,
            expire_a=expire_a.isoformat(),
            enseignant=EnseignantConnecte(id=utilisateur.uid, nom=utilisateur.nom),
        )

    def deconnecter(self, jeton: str | None) -> None:
        """Revoke the current token until it expires; nothing to do without a valid one."""
        if jeton is None:
            return
        try:
            claims = decode_token_claims(jeton, self._settings)
        except AuthenticationError:
            return
        jti = claims.get("jti")
        if not isinstance(jti, str):
            return
        with _base_disponible(), transaction(self._conn):
            self._repo.revoquer(
                jti,
                datetime.fromtimestamp(claims["exp"], timezone.utc),
                datetime.now(timezone.utc),
            )
