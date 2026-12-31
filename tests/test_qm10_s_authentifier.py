"""Tests CU1.1 (docs/specs/QM-10.md) : s'authentifier (enseignant) via le LDAP de l'IUT.

Les routes sont testées avec un faux annuaire (``get_ldap_client`` remplacé) ; le vrai client
``ldap3`` est testé à part contre l'annuaire simulé de ldap3 (``MOCK_SYNC``).
"""

import sqlite3
from collections.abc import Iterator
from datetime import datetime, timedelta, timezone
from typing import Any

import pytest
from fastapi.testclient import TestClient
from ldap3 import MOCK_SYNC, Connection, Server

from app.auth.jwt_handler import decode_token_claims
from app.auth.ldap_client import Ldap3Client, LdapUser
from app.config import Settings
from app.dependencies import get_ldap_client
from app.exceptions import LdapUnavailableError

BASE = "ou=utilisateurs,o=iut.univ-paris8.fr"
DN_PROF = f"uid=epouliquen,ou=cd,ou=profs,ou=enseignement,{BASE}"
DN_ETUDIANT = f"uid=lmorel,ou=info2,ou=etudiants,ou=enseignement,{BASE}"
MOT_DE_PASSE = "Bon-Mot-De-Passe-1"


class FauxAnnuaire:
    """``LdapClient`` des tests : deux comptes, et une panne à la demande."""

    def __init__(self) -> None:
        self.comptes = {
            "epouliquen": LdapUser("epouliquen", "Eric POULIQUEN", "e.p@iut.fr", DN_PROF),
            "lmorel": LdapUser("lmorel", "Léa MOREL", None, DN_ETUDIANT),
        }
        self.en_panne = False
        self.appels: list[str] = []

    def authentifier(self, identifiant: str, mot_de_passe: str) -> LdapUser | None:
        """Le compte si le mot de passe est le bon."""
        self.appels.append(identifiant)
        if self.en_panne:
            raise LdapUnavailableError()
        compte = self.comptes.get(identifiant.lower())
        return compte if compte is not None and mot_de_passe == MOT_DE_PASSE else None


@pytest.fixture
def annuaire(client: TestClient) -> Iterator[FauxAnnuaire]:
    """Le faux annuaire branché sur l'application."""
    faux = FauxAnnuaire()
    client.app.dependency_overrides[get_ldap_client] = lambda: faux  # type: ignore[attr-defined]
    yield faux
    client.app.dependency_overrides.clear()  # type: ignore[attr-defined]


def connexion(client: TestClient, identifiant: Any, mot_de_passe: Any = MOT_DE_PASSE) -> Any:
    """POST /api/auth/login."""
    return client.post(
        "/api/auth/login", json={"identifiant": identifiant, "motDePasse": mot_de_passe}
    )


def verifier_erreur(reponse: Any, statut: int, code: str) -> dict[str, Any]:
    """Statut et code d'erreur au format de l'équipe ; renvoie le corps."""
    assert reponse.status_code == statut, reponse.text
    payload: dict[str, Any] = reponse.json()
    assert payload["erreur"] == code
    assert payload["message"]
    return payload


def bearer(jeton: str) -> dict[str, str]:
    """En-tête d'authentification."""
    return {"Authorization": f"Bearer {jeton}"}


# --- Scénario nominal -----------------------------------------------------------------------


def test_connexion_nominale(
    client: TestClient, annuaire: FauxAnnuaire, settings: Settings
) -> None:
    reponse = connexion(client, "epouliquen")

    assert reponse.status_code == 200, reponse.text
    corps = reponse.json()
    assert corps["enseignant"] == {"id": "epouliquen", "nom": "Eric POULIQUEN"}
    claims = decode_token_claims(corps["jetonSession"], settings)
    assert claims["sub"] == "epouliquen"
    assert datetime.fromisoformat(corps["expireA"]) == datetime.fromtimestamp(
        claims["exp"], timezone.utc
    )
    assert datetime.fromisoformat(corps["expireA"]) > datetime.now(timezone.utc)
    moi = client.get("/api/auth/me", headers=bearer(corps["jetonSession"]))
    assert moi.json() == {"idEnseignant": "epouliquen"}
    assert annuaire.appels == ["epouliquen"]


@pytest.mark.usefixtures("annuaire")
def test_aucun_mot_de_passe_en_base(client: TestClient, db: sqlite3.Connection) -> None:
    assert connexion(client, "epouliquen", "mauvais").status_code == 401
    assert connexion(client, "epouliquen").status_code == 200

    for (table,) in db.execute("SELECT name FROM sqlite_master WHERE type = 'table'"):
        for ligne in db.execute(f"SELECT * FROM {table}"):
            assert MOT_DE_PASSE not in str(tuple(ligne)) and "mauvais" not in str(tuple(ligne))


@pytest.mark.parametrize(
    "body, champs",
    [
        ({}, ["identifiant", "motDePasse"]),
        ({"identifiant": "  ", "motDePasse": "x"}, ["identifiant"]),
        ({"identifiant": "epouliquen", "motDePasse": ""}, ["motDePasse"]),
    ],
)
def test_400_champs_manquants(
    client: TestClient, annuaire: FauxAnnuaire, body: dict[str, Any], champs: list[str]
) -> None:
    payload = verifier_erreur(client.post("/api/auth/login", json=body), 400, "VALIDATION")

    assert [d["champ"] for d in payload["details"]] == champs
    assert not annuaire.appels


def test_400_type_invalide(client: TestClient, annuaire: FauxAnnuaire) -> None:
    verifier_erreur(connexion(client, 12, ["x"]), 400, "VALIDATION")
    assert not annuaire.appels


# --- A1 : identifiants incorrects -----------------------------------------------------------


@pytest.mark.parametrize("identifiant, mot_de_passe", [("epouliquen", "faux"), ("inconnu", "x")])
def test_a1_401_message_generique(
    client: TestClient, annuaire: FauxAnnuaire, identifiant: str, mot_de_passe: str
) -> None:
    payload = verifier_erreur(
        connexion(client, identifiant, mot_de_passe), 401, "IDENTIFIANTS_INVALIDES"
    )

    assert payload["message"] == "Identifiant ou mot de passe incorrect."
    assert annuaire.appels


# --- A2 : blocage temporaire ----------------------------------------------------------------


def echouer(client: TestClient, fois: int, identifiant: str = "epouliquen") -> None:
    """``fois`` connexions avec un mauvais mot de passe."""
    for _ in range(fois):
        assert connexion(client, identifiant, "faux").status_code == 401


def test_a2_blocage_apres_5_echecs(client: TestClient, annuaire: FauxAnnuaire) -> None:
    echouer(client, 5)
    annuaire.appels.clear()

    payload = verifier_erreur(connexion(client, "epouliquen"), 429, "TROP_DE_TENTATIVES")

    assert 0 < payload["dureeRestante"] <= 600
    assert "10 minutes" in payload["message"]
    assert not annuaire.appels  # le compte bloqué n'interroge même pas l'annuaire


def test_a2_blocage_par_identifiant_sans_casse(client: TestClient, annuaire: FauxAnnuaire) -> None:
    echouer(client, 5, "EPouliquen")

    verifier_erreur(connexion(client, "epouliquen"), 429, "TROP_DE_TENTATIVES")
    assert connexion(client, "lmorel").status_code == 403  # un autre identifiant n'est pas bloqué
    assert annuaire.appels[-1] == "lmorel"


@pytest.mark.usefixtures("annuaire")
def test_a2_fin_du_blocage(client: TestClient, db: sqlite3.Connection) -> None:
    echouer(client, 5)
    passe = (datetime.now(timezone.utc) - timedelta(seconds=1)).isoformat()
    db.execute(
        "UPDATE login_echecs SET bloque_jusqua = ?, premier_echec = ?",
        (passe, (datetime.now(timezone.utc) - timedelta(minutes=11)).isoformat()),
    )

    assert connexion(client, "epouliquen").status_code == 200
    assert db.execute("SELECT COUNT(*) FROM login_echecs").fetchone()[0] == 0


@pytest.mark.usefixtures("annuaire")
def test_un_succes_remet_le_compteur_a_zero(client: TestClient) -> None:
    echouer(client, 4)
    assert connexion(client, "epouliquen").status_code == 200

    echouer(client, 4)

    assert connexion(client, "epouliquen").status_code == 200


@pytest.mark.usefixtures("annuaire")
def test_echecs_anciens_oublies(client: TestClient, db: sqlite3.Connection) -> None:
    echouer(client, 4)
    ancien = (datetime.now(timezone.utc) - timedelta(minutes=11)).isoformat()
    db.execute("UPDATE login_echecs SET premier_echec = ?", (ancien,))

    echouer(client, 1)

    assert db.execute("SELECT nb_echecs FROM login_echecs").fetchone()[0] == 1
    assert connexion(client, "epouliquen").status_code == 200


# --- A3 et compte étudiant ------------------------------------------------------------------


def test_a3_503_annuaire_injoignable(
    client: TestClient, annuaire: FauxAnnuaire, db: sqlite3.Connection
) -> None:
    annuaire.en_panne = True

    verifier_erreur(connexion(client, "epouliquen"), 503, "LDAP_INDISPONIBLE")
    assert db.execute("SELECT COUNT(*) FROM login_echecs").fetchone()[0] == 0


@pytest.mark.usefixtures("annuaire")
def test_403_compte_etudiant(client: TestClient, db: sqlite3.Connection) -> None:
    payload = verifier_erreur(connexion(client, "lmorel"), 403, "ACCES_REFUSE")

    assert "réservé aux enseignants" in payload["message"]
    assert db.execute("SELECT COUNT(*) FROM login_echecs").fetchone()[0] == 0


def test_503_sans_annuaire_configure(client: TestClient) -> None:
    verifier_erreur(connexion(client, "epouliquen"), 503, "LDAP_INDISPONIBLE")


# --- Déconnexion ----------------------------------------------------------------------------


@pytest.mark.usefixtures("annuaire")
def test_deconnexion_invalide_le_jeton(client: TestClient, seed_course: Any) -> None:
    seed_course("epouliquen", "Réseaux", 3)
    premier = connexion(client, "epouliquen").json()["jetonSession"]
    second = connexion(client, "epouliquen").json()["jetonSession"]
    assert client.get("/api/cours", headers=bearer(premier)).status_code == 200

    assert client.post("/api/auth/logout", headers=bearer(premier)).status_code == 204

    verifier_erreur(client.get("/api/cours", headers=bearer(premier)), 401, "NON_AUTHENTIFIE")
    verifier_erreur(
        client.get("/api/auth/me", headers={"Cookie": f"access_token={premier}"}),
        401,
        "NON_AUTHENTIFIE",
    )
    assert client.get("/api/cours", headers=bearer(second)).status_code == 200


def test_deconnexion_sans_jeton(client: TestClient) -> None:
    reponse = client.post("/api/auth/logout")

    assert reponse.status_code == 204


@pytest.mark.usefixtures("annuaire")
def test_deconnexion_purge_les_jetons_expires(
    client: TestClient, db: sqlite3.Connection, settings: Settings
) -> None:
    db.execute(
        "INSERT INTO jetons_revoques (jti, expire_a) VALUES ('vieux', '2020-01-01T00:00:00+00:00')"
    )
    jeton = connexion(client, "epouliquen").json()["jetonSession"]

    assert client.post("/api/auth/logout", headers=bearer(jeton)).status_code == 204

    restants = [r[0] for r in db.execute("SELECT jti FROM jetons_revoques")]
    assert restants == [decode_token_claims(jeton, settings)["jti"]]


# --- Vrai client ldap3 contre l'annuaire simulé -----------------------------------------------


@pytest.fixture
def serveur() -> Server:
    """Annuaire simulé : un enseignant et un étudiant."""
    server = Server("annuaire-de-test")
    admin = Connection(server, client_strategy=MOCK_SYNC)
    comptes = ((DN_PROF, "epouliquen", "Eric POULIQUEN"), (DN_ETUDIANT, "lmorel", "Léa MOREL"))
    for dn, uid, cn in comptes:
        admin.strategy.add_entry(
            dn,
            {
                "objectClass": ["inetOrgPerson"],
                "uid": uid,
                "cn": cn,
                "mail": f"{uid}@iut.univ-paris8.fr",
                "description": "Prof CD",
                "userPassword": MOT_DE_PASSE,
            },
        )
    return server


def test_ldap3_recherche_puis_bind(serveur: Server, settings: Settings) -> None:
    client = Ldap3Client(settings, server=serveur, strategy=MOCK_SYNC)

    compte = client.authentifier("epouliquen", MOT_DE_PASSE)

    mail = "epouliquen@iut.univ-paris8.fr"
    assert compte == LdapUser("epouliquen", "Eric POULIQUEN", mail, DN_PROF)
    assert compte.user_type == "enseignant"


def test_ldap3_mauvais_mot_de_passe_ou_inconnu(serveur: Server, settings: Settings) -> None:
    client = Ldap3Client(settings, server=serveur, strategy=MOCK_SYNC)

    assert client.authentifier("epouliquen", "faux") is None
    assert client.authentifier("inconnu", MOT_DE_PASSE) is None


def test_ldap3_filtre_echappe(serveur: Server, settings: Settings) -> None:
    """Pas d'injection LDAP : ``*`` ne trouve pas n'importe quel compte."""
    client = Ldap3Client(settings, server=serveur, strategy=MOCK_SYNC)

    assert client.authentifier("*", MOT_DE_PASSE) is None
    assert client.authentifier("epouliquen)(uid=*", MOT_DE_PASSE) is None


def test_ldap3_type_de_compte_etudiant(serveur: Server, settings: Settings) -> None:
    compte = Ldap3Client(settings, server=serveur, strategy=MOCK_SYNC).authentifier(
        "lmorel", MOT_DE_PASSE
    )

    assert compte is not None and compte.user_type == "etudiant"


def test_ldap3_serveur_injoignable(settings: Settings) -> None:
    injoignable = settings.model_copy(
        update={"ldap_host": "127.0.0.1", "ldap_port": 1, "ldap_timeout_seconds": 1.0}
    )

    with pytest.raises(LdapUnavailableError):
        Ldap3Client(injoignable).authentifier("epouliquen", MOT_DE_PASSE)
