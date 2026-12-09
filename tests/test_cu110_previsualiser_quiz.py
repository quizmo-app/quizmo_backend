"""Tests de recette CU1.10 (docs/specs/CU1.10.md) : prévisualiser un quiz.

L'aperçu relit le quiz par ``GET /api/quiz/{idQuiz}`` (QM-12) ; le contrôle de la réponse et le
minuteur tournent côté front. Le back garantit le contenu affiché, les bonnes réponses, les
droits et l'absence de toute écriture.
"""

import sqlite3
import struct
import zlib
from collections.abc import Callable
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.courses.records import CourseRecord, VersionRecord
from tests.conftest import TEACHER_A

SeedCourse = Callable[..., tuple[CourseRecord, VersionRecord]]

DUREE = 20


def _bloc_png(nom: bytes, donnees: bytes) -> bytes:
    corps = nom + donnees
    return struct.pack(">I", len(donnees)) + corps + struct.pack(">I", zlib.crc32(corps))


PNG = (
    b"\x89PNG\r\n\x1a\n"
    + _bloc_png(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0))
    + _bloc_png(b"IDAT", zlib.compress(b"\x00\xff\x00\x00"))
    + _bloc_png(b"IEND", b"")
)


def qcm(enonce: str, bonne: str, mauvaise: str) -> dict[str, Any]:
    """Une question QCM de 20 s : option ``a`` correcte, option ``b`` incorrecte."""
    return {
        "type": "QCM",
        "enonce": enonce,
        "duree": DUREE,
        "configuration": {
            "options": [
                {"id": "a", "libelle": bonne, "correcte": True},
                {"id": "b", "libelle": mauvaise, "correcte": False},
            ],
            "choixMultiple": False,
        },
    }


QUESTIONS = [
    qcm("Quelle commande lit des données ?", "SELECT", "DELETE"),
    qcm("Quelle clause filtre les lignes ?", "WHERE", "ORDER BY"),
    qcm("Quelle commande ajoute une ligne ?", "INSERT", "DROP"),
]


@pytest.fixture
def jeu(
    client: TestClient,
    seed_course: SeedCourse,
    add_leaderboard: Callable[..., dict[str, int]],
    headers_a: dict[str, str],
) -> dict[str, int]:
    """A possède Q1 : 3 QCM de 20 s, la 2e avec une image ; un classement dans le cours."""
    cours, _ = seed_course(TEACHER_A, "Bases de données", 10)
    corps = {"titre": "Q1", "dureeDefaut": DUREE, "apresPage": 3, "questions": QUESTIONS}
    reponse = client.post(f"/api/cours/{cours.id}/quiz", headers=headers_a, json=corps)
    assert reponse.status_code == 201, reponse.text
    q1 = reponse.json()
    image = client.post(
        f"/api/questions/{q1['questions'][1]['idQuestion']}/image",
        files={"image": ("schema.png", PNG, "image/png")},
        headers=headers_a,
    )
    assert image.status_code == 200, image.text
    add_leaderboard(cours.id, 8)
    return {"cours": cours.id, "q1": int(q1["idQuiz"])}


def previsualiser(client: TestClient, id_quiz: int, headers: dict[str, str] | None = None) -> Any:
    """Ce que le bouton « Prévisualiser » appelle ; sans ``headers``, l'appel part sans jeton."""
    return client.get(f"/api/quiz/{id_quiz}", headers=headers or {})


def apercu(client: TestClient, id_quiz: int, headers: dict[str, str]) -> dict[str, Any]:
    """Le quiz tel que l'aperçu le reçoit."""
    reponse = previsualiser(client, id_quiz, headers)
    assert reponse.status_code == 200, reponse.text
    return dict(reponse.json())


def corriger(question: dict[str, Any], choix: str) -> tuple[bool, list[str]]:
    """Ce que fait l'aperçu : l'option choisie est-elle correcte, et lesquelles le sont."""
    options = question["configuration"]["options"]
    bonnes = [option["id"] for option in options if option["correcte"]]
    return choix in bonnes, bonnes


def toute_la_base(db: sqlite3.Connection) -> dict[str, list[tuple[Any, ...]]]:
    """Le contenu de chaque table, pour vérifier que rien n'a été créé ni modifié."""
    tables = [
        row[0]
        for row in db.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
        )
    ]
    return {
        table: [tuple(r) for r in db.execute(f"SELECT * FROM {table} ORDER BY rowid")]  # noqa: S608
        for table in tables
    }


def verifier_erreur(reponse: Any, statut: int, code: str) -> None:
    """Statut et code d'erreur au format de l'équipe."""
    assert reponse.status_code == statut, reponse.text
    assert reponse.json()["erreur"] == code
    assert reponse.json()["message"]


def test_r110_01_ouvrir_l_apercu(
    client: TestClient, jeu: dict[str, int], headers_a: dict[str, str]
) -> None:
    quiz = apercu(client, jeu["q1"], headers_a)

    premiere = quiz["questions"][0]
    assert premiere["enonce"] == "Quelle commande lit des données ?"
    assert premiere["duree"] == DUREE
    assert [o["libelle"] for o in premiere["configuration"]["options"]] == ["SELECT", "DELETE"]
    assert premiere["image"] is None
    # L'image de la 2e question est lisible sans jeton, comme sur l'écran étudiant.
    image = quiz["questions"][1]["image"]
    assert image["urlRelative"].startswith("/api/medias/")
    servie = client.get(image["urlRelative"])
    assert servie.status_code == 200
    assert servie.content == PNG


def test_r110_02_naviguer(
    client: TestClient, jeu: dict[str, int], headers_a: dict[str, str]
) -> None:
    questions = apercu(client, jeu["q1"], headers_a)["questions"]

    assert [q["ordre"] for q in questions] == [1, 2, 3]
    assert [q["enonce"] for q in questions] == [q["enonce"] for q in QUESTIONS]
    assert all(q["duree"] == DUREE for q in questions)


def test_r110_03_bonne_reponse(
    client: TestClient, jeu: dict[str, int], headers_a: dict[str, str]
) -> None:
    for question in apercu(client, jeu["q1"], headers_a)["questions"]:
        correcte, _ = corriger(question, "a")
        assert correcte


def test_r110_04_mauvaise_reponse(
    client: TestClient, jeu: dict[str, int], headers_a: dict[str, str]
) -> None:
    for question in apercu(client, jeu["q1"], headers_a)["questions"]:
        correcte, bonnes = corriger(question, "b")
        assert not correcte
        assert bonnes == ["a"]  # l'aperçu peut montrer la bonne réponse


def test_r110_05_aucune_trace(
    client: TestClient, jeu: dict[str, int], headers_a: dict[str, str], db: sqlite3.Connection
) -> None:
    avant = toute_la_base(db)

    for _ in range(4):  # R110-01 à 04 : ouvrir, naviguer, répondre juste puis faux
        apercu(client, jeu["q1"], headers_a)

    assert toute_la_base(db) == avant
    for table in ("quiz_sessions", "participants", "reponses"):
        assert db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == 0  # noqa: S608
    classement = client.get(f"/api/cours/{jeu['cours']}", headers=headers_a).json()
    assert [i["type"] for i in classement["insertions"]] == ["QUIZ", "LEADERBOARD"]


# R110-06 (fin du minuteur) : comportement à clarifier dans le cahier, et entièrement côté front.


def test_r110_07_quiz_d_un_autre_enseignant(
    client: TestClient,
    jeu: dict[str, int],
    headers_b: dict[str, str],
    db: sqlite3.Connection,
) -> None:
    avant = toute_la_base(db)

    verifier_erreur(previsualiser(client, jeu["q1"], headers_b), 403, "ACCES_REFUSE")
    assert toute_la_base(db) == avant


def test_r110_08_quiz_inexistant(client: TestClient, headers_a: dict[str, str]) -> None:
    verifier_erreur(previsualiser(client, 9999, headers_a), 404, "QUIZ_INTROUVABLE")


def test_r110_09_sans_session(client: TestClient, jeu: dict[str, int]) -> None:
    # La redirection vers la connexion est faite par le front sur ce 401.
    verifier_erreur(previsualiser(client, jeu["q1"]), 401, "NON_AUTHENTIFIE")
