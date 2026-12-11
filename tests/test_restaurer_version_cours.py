"""Tests de recette « Restaurer une version de cours » (RR-01 à RR-11).

Jeu de données de la recette : CA (A, v1 puis v2 courante), CB (A, v1, v2, v3 courante,
placements de quiz différents dans chaque version), CC (A, une seule version).
"""

import sqlite3
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.courses.records import CourseRecord, VersionRecord
from app.database import transaction
from app.services import cours as service_cours
from tests.conftest import TEACHER_A

SeedCourse = Callable[..., tuple[CourseRecord, VersionRecord]]
SeedNextVersion = Callable[[int, VersionRecord, int], VersionRecord]
AddQuiz = Callable[..., dict[str, Any]]


def verifier_erreur(reponse: Any, statut: int, code: str) -> None:
    """Statut et code d'erreur au format de l'équipe."""
    assert reponse.status_code == statut, reponse.text
    assert reponse.json()["erreur"] == code
    assert reponse.json()["message"]


def restaurer(client: TestClient, id_cours: int, id_version: int, headers: dict[str, str]) -> Any:
    """Envoie POST /api/cours/{id}/versions/{id}/restore."""
    return client.post(f"/api/cours/{id_cours}/versions/{id_version}/restore", headers=headers)


def numeros_de_version(db: sqlite3.Connection, id_cours: int) -> list[int]:
    """Numéros de version restants pour un cours, du plus ancien au plus récent."""
    return [
        int(row["version_number"])
        for row in db.execute(
            "SELECT version_number FROM course_versions"
            " WHERE course_id = ? ORDER BY version_number",
            (id_cours,),
        ).fetchall()
    ]


@pytest.fixture
def ca(
    seed_course: SeedCourse, seed_next_version: SeedNextVersion, add_quiz: AddQuiz,
    headers_a: dict[str, str],
) -> dict[str, Any]:
    """CA : v1 (1 quiz après la page 2) puis v2 courante (sans insertion : v2 est une simple
    mise à jour de test, pas un appel à nouvelle_version, donc les insertions ne sont pas
    reportées)."""
    course, v1 = seed_course(TEACHER_A, "CA", 6)
    quiz = add_quiz(headers_a, course.id, 2)
    v2 = seed_next_version(course.id, v1, 6)
    return {"id": course.id, "v1": v1.id, "v2": v2.id, "quiz_id": int(quiz["idQuiz"])}


@pytest.fixture
def cb(
    seed_course: SeedCourse, seed_next_version: SeedNextVersion, add_quiz: AddQuiz,
    headers_a: dict[str, str],
) -> dict[str, Any]:
    """CB : v1 (quiz après p.2), v2 (quiz après p.3), v3 courante."""
    course, v1 = seed_course(TEACHER_A, "CB", 8)
    add_quiz(headers_a, course.id, 2)
    v2 = seed_next_version(course.id, v1, 8)
    add_quiz(headers_a, course.id, 3)
    v3 = seed_next_version(course.id, v2, 8)
    return {"id": course.id, "v1": v1.id, "v2": v2.id, "v3": v3.id}


@pytest.fixture
def cc(seed_course: SeedCourse) -> dict[str, Any]:
    """CC : une seule version."""
    course, v1 = seed_course(TEACHER_A, "CC", 4)
    return {"id": course.id, "v1": v1.id}


# --- RR-01 : restaurer avec 2 versions ---------------------------------------------------


def test_rr01_restaurer_avec_deux_versions(
    client: TestClient, ca: dict[str, Any], headers_a: dict[str, str]
) -> None:
    avant = client.get(f"/api/cours/{ca['id']}", headers=headers_a).json()

    reponse = restaurer(client, ca["id"], ca["v1"], headers_a)

    assert reponse.status_code == 200, reponse.text
    corps = reponse.json()
    assert corps["version"] == 3
    assert corps["origine"] == "RESTAURATION"
    assert corps["idVersionSource"] == ca["v1"]
    assert corps["nbPages"] == avant["nbPages"]
    # mêmes placements que v1 (celui restauré), pas que v2 (la version courante avant l'appel)
    assert [i["apresPage"] for i in corps["insertions"]] == [2]
    assert corps["insertions"][0]["idQuiz"] == ca["quiz_id"]


# --- RR-02 : restaurer avec 3 versions (purge) -------------------------------------------


def test_rr02_restaurer_avec_trois_versions_purge_la_plus_ancienne(
    client: TestClient, cb: dict[str, Any], db: sqlite3.Connection, headers_a: dict[str, str]
) -> None:
    reponse = restaurer(client, cb["id"], cb["v1"], headers_a)

    assert reponse.status_code == 200, reponse.text
    corps = reponse.json()
    assert corps["version"] == 4
    assert corps["origine"] == "RESTAURATION"

    assert numeros_de_version(db, cb["id"]) == [2, 3, 4]  # v1 purgée ; historique v2, v3, v4


# --- RR-03 : annuler une restauration (restaurer une restauration) -----------------------


def test_rr03_annuler_une_restauration(
    client: TestClient, cb: dict[str, Any], db: sqlite3.Connection, headers_a: dict[str, str]
) -> None:
    restaurer(client, cb["id"], cb["v1"], headers_a)  # RR-02 : crée v4, purge v1

    reponse = restaurer(client, cb["id"], cb["v3"], headers_a)

    assert reponse.status_code == 200, reponse.text
    corps = reponse.json()
    assert corps["version"] == 5
    assert corps["idVersionSource"] == cb["v3"]

    assert numeros_de_version(db, cb["id"]) == [3, 4, 5]  # v2 purgée


# --- RR-04 : la purge épargne les quiz ---------------------------------------------------


def test_rr04_la_purge_epargne_les_quiz(
    client: TestClient, cb: dict[str, Any], headers_a: dict[str, str]
) -> None:
    avant = client.get("/api/cours", headers=headers_a).json()
    nb_quiz_avant = next(c["nbQuiz"] for c in avant if c["idCours"] == cb["id"])

    restaurer(client, cb["id"], cb["v1"], headers_a)  # purge v1

    apres = client.get("/api/cours", headers=headers_a).json()
    nb_quiz_apres = next(c["nbQuiz"] for c in apres if c["idCours"] == cb["id"])
    assert nb_quiz_apres == nb_quiz_avant  # tous les quiz existent toujours


# --- RR-05 : le fichier PDF partagé n'est pas effacé -------------------------------------


def test_rr05_fichier_pdf_partage_non_efface(
    client: TestClient, cb: dict[str, Any], settings: Any, headers_a: dict[str, str]
) -> None:
    chemin_v1 = settings.storage_dir / str(cb["id"]) / "v1.pdf"
    assert chemin_v1.is_file()

    restaurer(client, cb["id"], cb["v1"], headers_a)  # v4 lit le fichier de v1 ; v1 purgée

    assert chemin_v1.is_file()  # v4 l'utilise encore


# --- RR-06 : numérotation jamais réutilisée ----------------------------------------------


def test_rr06_numerotation_jamais_reutilisee(
    client: TestClient, cb: dict[str, Any], db: sqlite3.Connection, headers_a: dict[str, str]
) -> None:
    restaurer(client, cb["id"], cb["v1"], headers_a)  # crée v4, purge v1
    restaurer(client, cb["id"], cb["v3"], headers_a)  # crée v5, purge v2

    numeros = numeros_de_version(db, cb["id"])
    assert len(numeros) == len(set(numeros))  # jamais de doublon, même après purge


# --- RR-07 : restaurer la version courante -----------------------------------------------


def test_rr07_restaurer_la_version_courante(
    client: TestClient, ca: dict[str, Any], headers_a: dict[str, str]
) -> None:
    reponse = restaurer(client, ca["id"], ca["v2"], headers_a)

    verifier_erreur(reponse, 409, "VERSION_DEJA_COURANTE")


# --- RR-09 : une seule version (CC) -------------------------------------------------------


def test_rr09_une_seule_version_restaure_quand_meme_refuse(
    client: TestClient, cc: dict[str, Any], headers_a: dict[str, str]
) -> None:
    """Le bouton est masqué côté front ; côté back, restaurer l'unique version = la restaurer
    courante, donc refusé."""
    reponse = restaurer(client, cc["id"], cc["v1"], headers_a)

    verifier_erreur(reponse, 409, "VERSION_DEJA_COURANTE")


# --- RR-10 : droits et données -------------------------------------------------------------


def test_rr10_identifiant_mal_forme(
    client: TestClient, ca: dict[str, Any], headers_a: dict[str, str]
) -> None:
    # Le gestionnaire RequestValidationError de l'équipe (app/exceptions.py) ramène déjà tout
    # id mal formé à 400 VALIDATION : pas de fuite du 422 brut de FastAPI évoquée au §3.
    reponse = client.post(f"/api/cours/{ca['id']}/versions/abc/restore", headers=headers_a)
    verifier_erreur(reponse, 400, "VALIDATION")


def test_rr10_version_d_un_autre_cours(
    client: TestClient, ca: dict[str, Any], cb: dict[str, Any], headers_a: dict[str, str]
) -> None:
    reponse = restaurer(client, ca["id"], cb["v1"], headers_a)
    verifier_erreur(reponse, 404, "VERSION_INTROUVABLE")


def test_rr10_cours_d_un_autre_enseignant(
    client: TestClient, ca: dict[str, Any], headers_b: dict[str, str]
) -> None:
    reponse = restaurer(client, ca["id"], ca["v1"], headers_b)
    verifier_erreur(reponse, 403, "ACCES_REFUSE")


def test_rr10_sans_jeton(client: TestClient, ca: dict[str, Any]) -> None:
    reponse = client.post(f"/api/cours/{ca['id']}/versions/{ca['v1']}/restore")
    verifier_erreur(reponse, 401, "NON_AUTHENTIFIE")


def test_rr10_cours_introuvable(client: TestClient, headers_a: dict[str, str]) -> None:
    reponse = restaurer(client, 999999, 1, headers_a)
    verifier_erreur(reponse, 404, "COURS_INTROUVABLE")


# --- RR-11 : panne base pendant la transaction ---------------------------------------------


def test_rr11_panne_base_pendant_la_transaction(
    client: TestClient,
    cb: dict[str, Any],
    db: sqlite3.Connection,
    headers_a: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    avant = [
        dict(row)
        for row in db.execute(
            "SELECT * FROM course_versions WHERE course_id = ? ORDER BY id", (cb["id"],)
        ).fetchall()
    ]

    @contextmanager
    def commit_en_echec(connexion: sqlite3.Connection) -> Iterator[sqlite3.Connection]:
        with transaction(connexion):
            yield connexion
            raise sqlite3.OperationalError("disk I/O error")  # le COMMIT échoue

    monkeypatch.setattr(service_cours, "transaction", commit_en_echec)

    reponse = restaurer(client, cb["id"], cb["v1"], headers_a)

    verifier_erreur(reponse, 503, "BDD_INDISPONIBLE")
    apres = [
        dict(row)
        for row in db.execute(
            "SELECT * FROM course_versions WHERE course_id = ? ORDER BY id", (cb["id"],)
        ).fetchall()
    ]
    assert apres == avant  # rollback : aucune nouvelle version, aucune purge


def test_restauration_reutilise_le_meme_quiz(
    client: TestClient, ca: dict[str, Any], headers_a: dict[str, str]
) -> None:
    """Le placement copié pointe vers le même quiz, pas une copie."""
    restaurer(client, ca["id"], ca["v1"], headers_a)

    apres = client.get(f"/api/cours/{ca['id']}", headers=headers_a).json()
    assert apres["insertions"][0]["idQuiz"] == ca["quiz_id"]


# --- GET /api/cours/{id}/versions : historique des versions conservées ---------------------


def test_lister_versions_renvoie_historique_decroissant(
    client: TestClient,
    ca: dict[str, Any],
    cb: dict[str, Any],
    cc: dict[str, Any],
    headers_a: dict[str, str],
) -> None:
    rep_ca = client.get(f"/api/cours/{ca['id']}/versions", headers=headers_a)
    assert rep_ca.status_code == 200, rep_ca.text
    versions_ca = rep_ca.json()
    assert [v["version"] for v in versions_ca] == [2, 1]
    assert versions_ca[0]["idVersion"] == ca["v2"]
    assert versions_ca[0]["estCourante"] is True
    assert versions_ca[0]["nbQuiz"] == 0
    assert versions_ca[1]["idVersion"] == ca["v1"]
    assert versions_ca[1]["estCourante"] is False
    assert versions_ca[1]["origine"] == "IMPORT"
    assert versions_ca[1]["idVersionSource"] is None
    assert versions_ca[1]["nbQuiz"] == 1
    assert versions_ca[1]["nbPages"] == 6
    assert versions_ca[1]["dateCreation"]

    rep_cb = client.get(f"/api/cours/{cb['id']}/versions", headers=headers_a)
    assert rep_cb.status_code == 200, rep_cb.text
    assert [v["version"] for v in rep_cb.json()] == [3, 2, 1]
    assert [v["nbQuiz"] for v in rep_cb.json()] == [0, 1, 1]

    rep_cc = client.get(f"/api/cours/{cc['id']}/versions", headers=headers_a)
    assert rep_cc.status_code == 200, rep_cc.text
    assert len(rep_cc.json()) == 1
    assert rep_cc.json()[0]["estCourante"] is True


def test_lister_versions_reflete_restauration_et_purge(
    client: TestClient, cb: dict[str, Any], headers_a: dict[str, str]
) -> None:
    restaurer(client, cb["id"], cb["v1"], headers_a)  # RR-02 : crée v4, purge v1
    apres_rr02 = client.get(f"/api/cours/{cb['id']}/versions", headers=headers_a).json()
    assert [v["version"] for v in apres_rr02] == [4, 3, 2]
    assert apres_rr02[0]["estCourante"] is True
    assert apres_rr02[0]["origine"] == "RESTAURATION"
    assert apres_rr02[0]["idVersionSource"] is None  # v1 a été purgée (ON DELETE SET NULL)
    assert apres_rr02[0]["nbQuiz"] == 1

    restaurer(client, cb["id"], cb["v3"], headers_a)  # RR-03 : crée v5, purge v2
    apres_rr03 = client.get(f"/api/cours/{cb['id']}/versions", headers=headers_a).json()
    assert [v["version"] for v in apres_rr03] == [5, 4, 3]
    assert apres_rr03[0]["estCourante"] is True
    assert apres_rr03[0]["origine"] == "RESTAURATION"
    assert apres_rr03[0]["idVersionSource"] == cb["v3"]


def test_lister_versions_droits_et_erreurs(
    client: TestClient, ca: dict[str, Any], headers_a: dict[str, str], headers_b: dict[str, str]
) -> None:
    verifier_erreur(client.get(f"/api/cours/{ca['id']}/versions"), 401, "NON_AUTHENTIFIE")
    verifier_erreur(
        client.get(f"/api/cours/{ca['id']}/versions", headers=headers_b), 403, "ACCES_REFUSE"
    )
    verifier_erreur(
        client.get("/api/cours/999999/versions", headers=headers_a), 404, "COURS_INTROUVABLE"
    )
    verifier_erreur(client.get("/api/cours/abc/versions", headers=headers_a), 400, "VALIDATION")
