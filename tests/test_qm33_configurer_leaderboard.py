"""Tests CU3.1 (docs/specs/QM-33.md) : configurer un leaderboard."""

import sqlite3
from collections.abc import Callable
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.courses.records import CourseRecord, VersionRecord
from app.leaderboards.repository import LeaderboardRepository
from tests.conftest import TEACHER_A, TEACHER_B

SeedCourse = Callable[..., tuple[CourseRecord, VersionRecord]]


@pytest.fixture
def jeu(seed_course: SeedCourse, seed_uninserted_quiz: Callable[..., int]) -> dict[str, int]:
    """C1 et C2 de A avec Q1 et Q2 ; C3 de B avec QB."""
    c1, _ = seed_course(TEACHER_A, "C1", 5)
    c2, _ = seed_course(TEACHER_A, "C2", 5)
    c3, _ = seed_course(TEACHER_B, "C3", 5)
    return {
        "c1": c1.id,
        "c3": c3.id,
        "q1": seed_uninserted_quiz(c1.id, "Q1"),
        "q2": seed_uninserted_quiz(c2.id, "Q2"),
        "qb": seed_uninserted_quiz(c3.id, "QB"),
    }


def creer(client: TestClient, body: Any, headers: dict[str, str]) -> Any:
    """POST /api/leaderboards."""
    return client.post("/api/leaderboards", headers=headers, json=body)


def verifier_erreur(reponse: Any, statut: int, code: str) -> dict[str, Any]:
    """Statut et code d'erreur au format de l'équipe ; renvoie le corps."""
    assert reponse.status_code == statut, reponse.text
    payload: dict[str, Any] = reponse.json()
    assert payload["erreur"] == code
    assert payload["message"]
    return payload


def compter(db: sqlite3.Connection, table: str) -> int:
    """Nombre de lignes d'une table."""
    return int(db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0])


def test_creation_nominale_avec_des_quiz_de_plusieurs_cours(
    client: TestClient, jeu: dict[str, int], headers_a: dict[str, str], db: sqlite3.Connection
) -> None:
    body = {
        "idCours": jeu["c1"],
        "nom": "  Classement S1  ",
        "quizLies": [{"idQuiz": jeu["q1"], "coefficient": 2}, {"idQuiz": jeu["q2"]}],
    }

    reponse = creer(client, body, headers_a)

    assert reponse.status_code == 201, reponse.text
    corps = reponse.json()
    assert reponse.headers["Location"] == f"/api/leaderboards/{corps['idLeaderboard']}"
    assert corps == {
        "idLeaderboard": corps["idLeaderboard"],
        "idCours": jeu["c1"],
        "nom": "Classement S1",
        "quizLies": [
            {"idQuiz": jeu["q1"], "titre": "Q1", "coefficient": 2.0},
            {"idQuiz": jeu["q2"], "titre": "Q2", "coefficient": 1.0},
        ],
    }
    liens = LeaderboardRepository(db).list_linked_quizzes(corps["idLeaderboard"])
    assert [(l.quiz_id, l.coefficient) for l in liens] == [(jeu["q1"], 2.0), (jeu["q2"], 1.0)]


@pytest.mark.parametrize("quiz_lies", [{"quizLies": []}, {}])
def test_a1_leaderboard_vide(
    client: TestClient,
    jeu: dict[str, int],
    headers_a: dict[str, str],
    db: sqlite3.Connection,
    quiz_lies: dict[str, Any],
) -> None:
    reponse = creer(client, {"idCours": jeu["c1"], "nom": "Vide", **quiz_lies}, headers_a)

    assert reponse.status_code == 201, reponse.text
    assert reponse.json()["quizLies"] == []
    assert compter(db, "leaderboards") == 1


def test_le_leaderboard_cree_se_modifie_et_s_affiche(
    client: TestClient, jeu: dict[str, int], headers_a: dict[str, str]
) -> None:
    cree = creer(client, {"idCours": jeu["c1"], "nom": "L"}, headers_a).json()

    modifie = client.put(
        f"/api/leaderboards/{cree['idLeaderboard']}",
        headers=headers_a,
        json={"nom": "L2", "quizLies": [{"idQuiz": jeu["q1"], "coefficient": 1}]},
    )
    affiche = client.get(f"/api/leaderboards/{cree['idLeaderboard']}/affichage", headers=headers_a)

    assert modifie.status_code == 200, modifie.text
    assert affiche.status_code == 200, affiche.text
    assert affiche.json()["nom"] == "L2"


@pytest.mark.parametrize("nom", ["", "   ", None])
def test_400_nom_vide(
    client: TestClient,
    jeu: dict[str, int],
    headers_a: dict[str, str],
    db: sqlite3.Connection,
    nom: str | None,
) -> None:
    payload = verifier_erreur(
        creer(client, {"idCours": jeu["c1"], "nom": nom}, headers_a), 400, "VALIDATION"
    )

    assert payload["details"][0]["champ"] == "nom"
    assert compter(db, "leaderboards") == 0


@pytest.mark.parametrize("coefficient", [0, -2])
def test_400_coefficient_invalide(
    client: TestClient,
    jeu: dict[str, int],
    headers_a: dict[str, str],
    db: sqlite3.Connection,
    coefficient: float,
) -> None:
    body = {
        "idCours": jeu["c1"],
        "nom": "L",
        "quizLies": [{"idQuiz": jeu["q1"], "coefficient": coefficient}],
    }

    payload = verifier_erreur(creer(client, body, headers_a), 400, "VALIDATION")

    assert payload["details"][0]["code"] == "COEFFICIENT_INVALIDE"
    assert compter(db, "leaderboards") == 0


def test_400_cours_absent(
    client: TestClient, jeu: dict[str, int], headers_a: dict[str, str]
) -> None:
    payload = verifier_erreur(
        creer(client, {"nom": "L", "quizLies": [{"idQuiz": jeu["q1"]}]}, headers_a),
        400,
        "VALIDATION",
    )

    assert payload["details"][0] == {
        "champ": "idCours",
        "code": "CHAMP_OBLIGATOIRE",
        "message": "Ce champ est obligatoire",
    }


@pytest.mark.parametrize(
    "body",
    [
        {"idCours": "1", "nom": "L"},
        {"idCours": 1, "nom": "L", "quizLies": [{"idQuiz": 1, "coefficient": "deux"}]},
        {"idCours": 1, "nom": "L", "quizLies": [{"coefficient": 1}]},
        [],
    ],
)
def test_400_corps_mal_forme(
    client: TestClient, jeu: dict[str, int], headers_a: dict[str, str], body: Any
) -> None:
    assert jeu
    verifier_erreur(creer(client, body, headers_a), 400, "VALIDATION")


def test_400_quiz_en_double(
    client: TestClient, jeu: dict[str, int], headers_a: dict[str, str]
) -> None:
    body = {"idCours": jeu["c1"], "nom": "L", "quizLies": [{"idQuiz": jeu["q1"]}] * 2}

    payload = verifier_erreur(creer(client, body, headers_a), 400, "VALIDATION")

    assert payload["details"][0]["code"] == "QUIZ_EN_DOUBLE"


def test_401_sans_session(client: TestClient, jeu: dict[str, int]) -> None:
    verifier_erreur(creer(client, {"idCours": jeu["c1"], "nom": "L"}, {}), 401, "NON_AUTHENTIFIE")


def test_403_quiz_d_un_autre_enseignant(
    client: TestClient, jeu: dict[str, int], headers_a: dict[str, str], db: sqlite3.Connection
) -> None:
    body = {
        "idCours": jeu["c1"],
        "nom": "L",
        "quizLies": [{"idQuiz": jeu["q1"]}, {"idQuiz": jeu["qb"]}],
    }

    payload = verifier_erreur(creer(client, body, headers_a), 403, "ACCES_REFUSE")

    assert "vos propres quiz" in payload["message"]
    assert compter(db, "leaderboards") == 0


def test_403_cours_d_un_autre_enseignant(
    client: TestClient, jeu: dict[str, int], headers_a: dict[str, str], db: sqlite3.Connection
) -> None:
    reponse = creer(client, {"idCours": jeu["c3"], "nom": "L"}, headers_a)

    verifier_erreur(reponse, 403, "ACCES_REFUSE")
    assert compter(db, "leaderboards") == 0


def test_404_cours_introuvable(client: TestClient, headers_a: dict[str, str]) -> None:
    reponse = creer(client, {"idCours": 999, "nom": "L"}, headers_a)

    verifier_erreur(reponse, 404, "COURS_INTROUVABLE")


def test_404_quiz_introuvable(
    client: TestClient, jeu: dict[str, int], headers_a: dict[str, str], db: sqlite3.Connection
) -> None:
    body = {"idCours": jeu["c1"], "nom": "L", "quizLies": [{"idQuiz": 999}]}

    verifier_erreur(creer(client, body, headers_a), 404, "QUIZ_INTROUVABLE")
    assert compter(db, "leaderboards") == 0


def test_503_base_indisponible(
    client: TestClient,
    jeu: dict[str, int],
    headers_a: dict[str, str],
    db: sqlite3.Connection,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def panne(*_args: Any, **_kwargs: Any) -> None:
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(LeaderboardRepository, "_insert_links", panne)
    body = {"idCours": jeu["c1"], "nom": "L", "quizLies": [{"idQuiz": jeu["q1"]}]}

    verifier_erreur(creer(client, body, headers_a), 503, "BDD_INDISPONIBLE")
    assert compter(db, "leaderboards") == 0
