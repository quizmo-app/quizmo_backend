"""Tests de recette QM-16 (docs/specs/QM-16.md) : mettre à jour la version d'un cours.

La route POST /api/cours/{idCours}/versions et son comportement (insertions reportées,
alertes de repositionnement, panne base) sont déjà couverts en détail par QM-17
(tests/test_qm17_gestion_cours.py). Ce fichier ajoute les scénarios RV-xx propres au cahier de
recette QM-16 qui n'y sont pas déjà couverts : la page limite exacte (RV-03), le fait que la
présentation lit le nouveau PDF (RV-06), le repositionnement après coup (RV-07), et les droits
401/404 sur cette route précise (RV-09).

Jeu de données de la recette : C1 (A, 10 pages, Q1 après p.3, Q2 après p.8).
"""

import sqlite3
from collections.abc import Callable
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.courses.records import CourseRecord, VersionRecord
from tests.conftest import TEACHER_A
from tests.helpers import make_pdf_bytes

SeedCourse = Callable[..., tuple[CourseRecord, VersionRecord]]
AddQuiz = Callable[..., dict[str, Any]]


def verifier_erreur(reponse: Any, statut: int, code: str) -> None:
    """Statut et code d'erreur au format de l'équipe."""
    assert reponse.status_code == statut, reponse.text
    assert reponse.json()["erreur"] == code
    assert reponse.json()["message"]


def envoyer_version(
    client: TestClient,
    id_cours: int,
    contenu: bytes,
    headers: dict[str, str] | None,
    mime: str = "application/pdf",
) -> Any:
    """Envoie POST /api/cours/{id}/versions."""
    return client.post(
        f"/api/cours/{id_cours}/versions",
        files={"fichier": ("cours.pdf", contenu, mime)},
        headers=headers,
    )


def structurer(
    client: TestClient, id_cours: int, positions_: list[dict[str, Any]], headers: Any
) -> Any:
    """Envoie PUT /api/cours/{id}/structure."""
    return client.put(f"/api/cours/{id_cours}/structure", json=positions_, headers=headers)


@pytest.fixture
def c1(seed_course: SeedCourse, add_quiz: AddQuiz, headers_a: dict[str, str]) -> dict[str, Any]:
    """C1 : 10 pages, Q1 après la page 3, Q2 après la page 8."""
    course, _ = seed_course(TEACHER_A, "C1", 10)
    q1 = add_quiz(headers_a, course.id, 3)
    q2 = add_quiz(headers_a, course.id, 8)
    return {"id": course.id, "q1": int(q1["idQuiz"]), "q2": int(q2["idQuiz"])}


# --- RV-01 / RV-04 : longueur identique ou plus longue, tout PLACE -----------------------
# (déjà couverts en détail par test_t06_version_de_12_pages, QM-17 ; pas de retest ici.)


# --- RV-02 : PDF plus court ---------------------------------------------------------------


def test_rv02_pdf_plus_court(
    client: TestClient, c1: dict[str, Any], headers_a: dict[str, str]
) -> None:
    reponse = envoyer_version(client, c1["id"], make_pdf_bytes(6), headers_a)

    assert reponse.status_code == 200, reponse.text
    corps = reponse.json()
    assert [(i["apresPage"], i["idQuiz"]) for i in corps["insertions"]] == [
        (3, c1["q1"]),  # Q1 reste PLACE
        (6, c1["q2"]),  # Q2 ramené à la dernière page (A_REPOSITIONNER)
    ]
    assert [(a["apresPageAvant"], a["apresPage"], a["idQuiz"]) for a in corps["alertes"]] == [
        (8, 6, c1["q2"])
    ]


# --- RV-03 : page limite -------------------------------------------------------------------


def test_rv03_page_limite(
    client: TestClient, seed_course: SeedCourse, add_quiz: AddQuiz, headers_a: dict[str, str]
) -> None:
    """Un quiz après la dernière page de la nouvelle version reste PLACE (pas d'alerte)."""
    course, _ = seed_course(TEACHER_A, "Limite", 10)
    quiz = add_quiz(headers_a, course.id, 6)

    reponse = envoyer_version(client, course.id, make_pdf_bytes(6), headers_a)

    assert reponse.status_code == 200, reponse.text
    corps = reponse.json()
    assert corps["alertes"] == []
    assert [(i["apresPage"], i["idQuiz"]) for i in corps["insertions"]] == [
        (6, int(quiz["idQuiz"]))
    ]


# --- RV-05 : ancienne version conservée (jamais purgée, même au-delà de 3) ----------------


def test_rv05_anciennes_versions_jamais_purgees(
    client: TestClient, c1: dict[str, Any], headers_a: dict[str, str], db: sqlite3.Connection
) -> None:
    """Contrairement à « Restaurer une version » (CU1.11), un import normal ne purge jamais :
    l'historique n'est pas limité à 3 versions (§3 du cahier, tranché avec l'utilisateur)."""
    for nb_pages in (10, 9, 8, 7):  # 4 imports : v2, v3, v4, v5
        reponse = envoyer_version(client, c1["id"], make_pdf_bytes(nb_pages), headers_a)
        assert reponse.status_code == 200, reponse.text

    numeros = [
        row["version_number"]
        for row in db.execute(
            "SELECT version_number FROM course_versions"
            " WHERE course_id = ? ORDER BY version_number",
            (c1["id"],),
        ).fetchall()
    ]
    assert numeros == [1, 2, 3, 4, 5]  # aucune purge, même à 5 versions


# --- RV-06 : la présentation utilise le nouveau PDF ----------------------------------------


def test_rv06_presentation_utilise_le_nouveau_pdf(
    client: TestClient, c1: dict[str, Any], headers_a: dict[str, str]
) -> None:
    envoyer_version(client, c1["id"], make_pdf_bytes(10), headers_a)

    demarree = client.get(f"/api/cours/{c1['id']}/presentation", headers=headers_a)

    assert demarree.status_code == 200, demarree.text
    assert demarree.json()["version"] == 2


# --- RV-07 : repositionner après coup -------------------------------------------------------


def test_rv07_repositionner_apres_pdf_plus_court(
    client: TestClient, c1: dict[str, Any], headers_a: dict[str, str]
) -> None:
    avant = envoyer_version(client, c1["id"], make_pdf_bytes(6), headers_a).json()
    id_insertion_q2 = next(
        i["idInsertion"] for i in avant["insertions"] if i["idQuiz"] == c1["q2"]
    )

    reponse = structurer(
        client, c1["id"], [{"idInsertion": id_insertion_q2, "apresPage": 5}], headers_a
    )

    assert reponse.status_code == 200, reponse.text
    assert next(
        i["apresPage"] for i in reponse.json()["insertions"] if i["idQuiz"] == c1["q2"]
    ) == 5


# --- RV-08 : fichier invalide ----------------------------------------------------------------
# Le cahier attend 400 pour les trois cas (absent / vide / .docx). Le code existant (QM-11)
# distingue déjà : fichier absent → 400 FICHIER_MANQUANT, mais un contenu vide ou un .docx
# échouent la signature PDF → 415 FORMAT_NON_PDF. On garde ce comportement existant (repris
# tel quel par QM-17) plutôt que d'affaiblir le contrôle de format pour obtenir un 400 uniforme.


def test_rv08_fichier_absent(
    client: TestClient, c1: dict[str, Any], headers_a: dict[str, str]
) -> None:
    reponse = client.post(f"/api/cours/{c1['id']}/versions", headers=headers_a)
    verifier_erreur(reponse, 400, "FICHIER_MANQUANT")


@pytest.mark.parametrize(
    "contenu,mime",
    [(b"", "application/pdf"), (b"PK\x03\x04 contenu docx", "application/msword")],
    ids=["vide", "docx"],
)
def test_rv08_fichier_vide_ou_docx(
    client: TestClient, c1: dict[str, Any], headers_a: dict[str, str], contenu: bytes, mime: str
) -> None:
    reponse = envoyer_version(client, c1["id"], contenu, headers_a, mime)
    verifier_erreur(reponse, 415, "FORMAT_NON_PDF")


def test_rv08_rien_n_est_cree(
    client: TestClient, c1: dict[str, Any], headers_a: dict[str, str], db: sqlite3.Connection
) -> None:
    avant = db.execute(
        "SELECT version_number FROM course_versions WHERE course_id = ? AND is_active = 1",
        (c1["id"],),
    ).fetchone()["version_number"]

    envoyer_version(client, c1["id"], b"", headers_a)

    apres = db.execute(
        "SELECT version_number FROM course_versions WHERE course_id = ? AND is_active = 1",
        (c1["id"],),
    ).fetchone()["version_number"]
    assert apres == avant  # version courante inchangée


# --- RV-09 : droits ---------------------------------------------------------------------------


def test_rv09_cours_introuvable(client: TestClient, headers_a: dict[str, str]) -> None:
    reponse = envoyer_version(client, 999999, make_pdf_bytes(5), headers_a)
    verifier_erreur(reponse, 404, "COURS_INTROUVABLE")


def test_rv09_sans_jeton(client: TestClient, c1: dict[str, Any]) -> None:
    reponse = envoyer_version(client, c1["id"], make_pdf_bytes(5), None)
    verifier_erreur(reponse, 401, "NON_AUTHENTIFIE")


def test_rv09_cours_d_un_autre_enseignant(
    client: TestClient, c1: dict[str, Any], headers_b: dict[str, str]
) -> None:
    reponse = envoyer_version(client, c1["id"], make_pdf_bytes(5), headers_b)
    verifier_erreur(reponse, 403, "ACCES_REFUSE")


# --- RV-10 : erreur serveur après l'écriture du fichier ---------------------------------------
# Déjà couvert en détail par test_version_bdd_en_panne_apres_ecriture_du_fichier (QM-17) :
# 503 BDD_INDISPONIBLE (et non 500, §3 tranché comme pour CU1.11), rollback, fichier supprimé.
