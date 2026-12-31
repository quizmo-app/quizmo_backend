"""IUT directory client (CU1.1), following the team's LDAP process (SPECS.md).

1. Anonymous SUBTREE search of ``(uid=<identifier>)`` under ``ldap_base_dn`` to find the DN.
2. Direct bind with that DN and the password, then read ``cn``, ``mail`` and ``description``.
3. The account type comes from the DN: ``ou=profs`` is a teacher, ``ou=etudiants`` a student.

The password is only sent to the directory: it is never stored or logged.
"""

from dataclasses import dataclass
from typing import Any, Protocol

from ldap3 import BASE, SUBTREE, SYNC, Connection, Server
from ldap3.core.exceptions import LDAPException
from ldap3.utils.conv import escape_filter_chars

from app.config import Settings
from app.exceptions import LdapUnavailableError

ATTRIBUTS = ["uid", "cn", "mail", "description"]


@dataclass(frozen=True)
class LdapUser:
    """Account found in the directory once its password is checked."""

    uid: str
    nom: str
    mail: str | None
    dn: str

    @property
    def user_type(self) -> str:
        """``enseignant``, ``etudiant`` or ``unknown``, from the branches of the DN."""
        branches = {part.strip().lower() for part in self.dn.split(",")}
        if "ou=profs" in branches:
            return "enseignant"
        if "ou=etudiants" in branches:
            return "etudiant"
        return "unknown"


class LdapClient(Protocol):  # pylint: disable=too-few-public-methods
    """What the login needs from the directory (replaced by a fake in the tests)."""

    def authentifier(self, identifiant: str, mot_de_passe: str) -> LdapUser | None:
        """The account if the password is right, ``None`` otherwise; 503 if unreachable."""


def _premiere_valeur(entry: Any, attribut: str) -> str | None:
    values = entry[attribut].values if attribut in entry.entry_attributes else []
    return str(values[0]) if values else None


class Ldap3Client:
    """``LdapClient`` backed by ``ldap3`` (``server`` and ``strategy`` are for the tests)."""

    def __init__(
        self, settings: Settings, server: Server | None = None, strategy: str = SYNC
    ) -> None:
        self._settings = settings
        self._server = server
        self._strategy = strategy

    def _connexion(
        self, server: Server, dn: str | None = None, mot_de_passe: str | None = None
    ) -> Connection:
        return Connection(
            server,
            user=dn,
            password=mot_de_passe,
            client_strategy=self._strategy,
            receive_timeout=self._settings.ldap_timeout_seconds,
        )

    def _lier(self, connexion: Connection) -> bool:
        """Open the connection (STARTTLS if configured) and bind it."""
        if self._settings.ldap_use_tls:
            connexion.open()
            connexion.start_tls()
        return bool(connexion.bind())

    def authentifier(self, identifiant: str, mot_de_passe: str) -> LdapUser | None:
        """Search the DN anonymously, then bind with it: the account, or ``None`` if refused."""
        server = self._server
        if server is None:
            if not self._settings.ldap_host:
                raise LdapUnavailableError()
            server = Server(
                self._settings.ldap_host,
                port=self._settings.ldap_port,
                connect_timeout=self._settings.ldap_timeout_seconds,
            )
        try:
            anonyme = self._connexion(server)
            try:
                if not self._lier(anonyme):
                    raise LdapUnavailableError()
                anonyme.search(
                    self._settings.ldap_base_dn,
                    f"(uid={escape_filter_chars(identifiant)})",
                    SUBTREE,
                    attributes=ATTRIBUTS,
                )
                trouves = list(anonyme.entries)
            finally:
                anonyme.unbind()
            if len(trouves) != 1:
                return None  # unknown identifier: same answer as a wrong password
            dn = str(trouves[0].entry_dn)

            utilisateur = self._connexion(server, dn, mot_de_passe)
            try:
                if not self._lier(utilisateur):
                    return None
                utilisateur.search(dn, "(objectClass=*)", BASE, attributes=ATTRIBUTS)
                entree = utilisateur.entries[0] if utilisateur.entries else trouves[0]
            finally:
                utilisateur.unbind()
        except LDAPException as exc:
            raise LdapUnavailableError() from exc

        return LdapUser(
            uid=_premiere_valeur(entree, "uid") or identifiant,
            nom=_premiere_valeur(entree, "cn") or identifiant,
            mail=_premiere_valeur(entree, "mail"),
            dn=dn,
        )
