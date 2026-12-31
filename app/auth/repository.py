"""SQLite persistence of CU1.1: login failures per identifier and revoked tokens."""

import sqlite3
from datetime import datetime, timedelta


class AuthRepository:
    """Failure counters (brute-force protection) and the revoked-token list."""

    def __init__(self, connection: sqlite3.Connection) -> None:
        self._conn = connection

    def bloque_jusqua(self, identifiant: str) -> datetime | None:
        """End of the identifier's temporary block, if one was set."""
        row = self._conn.execute(
            "SELECT bloque_jusqua FROM login_echecs WHERE identifiant = ?", (identifiant,)
        ).fetchone()
        if row is None or row["bloque_jusqua"] is None:
            return None
        return datetime.fromisoformat(str(row["bloque_jusqua"]))

    def enregistrer_echec(
        self, identifiant: str, maintenant: datetime, seuil: int, fenetre: timedelta
    ) -> None:
        """Count one failure; ``seuil`` failures within ``fenetre`` block the identifier for it.

        Failures older than the window, or a block that is over, start a new count.
        """
        row = self._conn.execute(
            "SELECT nb_echecs, premier_echec FROM login_echecs WHERE identifiant = ?",
            (identifiant,),
        ).fetchone()
        if row is None or datetime.fromisoformat(str(row["premier_echec"])) <= maintenant - fenetre:
            nb_echecs, premier = 1, maintenant
        else:
            nb_echecs, premier = int(row["nb_echecs"]) + 1, datetime.fromisoformat(
                str(row["premier_echec"])
            )
        bloque = (maintenant + fenetre).isoformat() if nb_echecs >= seuil else None
        self._conn.execute(
            "INSERT INTO login_echecs (identifiant, nb_echecs, premier_echec, bloque_jusqua)"
            " VALUES (?, ?, ?, ?) ON CONFLICT (identifiant) DO UPDATE SET"
            " nb_echecs = excluded.nb_echecs, premier_echec = excluded.premier_echec,"
            " bloque_jusqua = excluded.bloque_jusqua",
            (identifiant, nb_echecs, premier.isoformat(), bloque),
        )

    def reinitialiser(self, identifiant: str) -> None:
        """Forget the failures of an identifier after a successful login."""
        self._conn.execute("DELETE FROM login_echecs WHERE identifiant = ?", (identifiant,))

    def revoquer(self, jti: str, expire_a: datetime, maintenant: datetime) -> None:
        """Revoke a token until it expires; drop the revocations that are no longer needed."""
        self._conn.execute(
            "DELETE FROM jetons_revoques WHERE expire_a <= ?", (maintenant.isoformat(),)
        )
        self._conn.execute(
            "INSERT OR IGNORE INTO jetons_revoques (jti, expire_a) VALUES (?, ?)",
            (jti, expire_a.isoformat()),
        )

    def est_revoque(self, jti: str) -> bool:
        """The token was revoked by a logout."""
        row = self._conn.execute("SELECT 1 FROM jetons_revoques WHERE jti = ?", (jti,)).fetchone()
        return row is not None
