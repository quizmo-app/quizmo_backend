"""Tests QM-37 / CU3.3 (docs/specs/QM-37.md) : modifier et supprimer un leaderboard."""

import sqlite3
from collections.abc import Callable
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.courses.records import CourseRecord, VersionRecord
from app.database import utc_now
from app.leaderboards.repository import LeaderboardRepository
from tests.conftest import TEACHER_A, TEACHER_B

SeedCourse = Callable[..., tuple[CourseRecord, VersionRecord]]


@pytest.fixture
def jeu(
    seed_course: SeedCourse,
    add_quiz: Callable[..., dict[str, Any]],
    add_leaderboard: Callable[..., dict[str, int]],
    seed_uninserted_quiz: Callable[..., int],
    headers_a: dict[str, str],
) -> dict[str, int]:
    """C1 de A (10 p) : Q1 après la page 4, L1 après la page 8 ; C2 de A : Q2 ; C3 de B : QB."""
    c1, _ = seed_course(TEACHER_A, "C1", 10)
    c2, _ = seed_course(TEACHER_A, "C2", 5)
    c3, _ = seed_course(TEACHER_B, "C3", 5)
    q1 = add_quiz(headers_a, c1.id, 4)
    leaderboard = add_leaderboard(c1.id, 8, "L1")
    return {
        "c1": c1.id,
        "q1": int(q1["idQuiz"]),
        "q2": seed_uninserted_quiz(c2.id, "Q2"),
        "qb": seed_uninserted_quiz(c3.id, "QB"),
        "l1": leaderboard["idLeaderboard"],
        "insertion": leaderboard["idInsertion"],
    }


def modifier(client: TestClient, id_lb: int, body: Any, headers: dict[str, str]) -> Any:
    """PUT /api/leaderboards/{id}."""
    return client.put(f"/api/leaderboards/{id_lb}", headers=headers, json=body)


def lies(jeu: dict[str, int], **coefficients: float) -> dict[str, Any]:
    """Corps avec les quiz du jeu : ``lies(jeu, q1=1, q2=2)``."""
    return {
        "nom": "Classement S1",
        "quizLies": [{"idQuiz": jeu[k], "coefficient": v} for k, v in coefficients.items()],
    }


def verifier_erreur(reponse: Any, statut: int, code: str) -> dict[str, Any]:
    """Statut et code d'erreur au format de l'équipe ; renvoie le corps."""
    assert reponse.status_code == statut, reponse.text
    payload: dict[str, Any] = reponse.json()
    assert payload["erreur"] == code
    assert payload["message"]
    return payload


def liens(db: sqlite3.Connection, id_lb: int) -> list[tuple[int, float]]:
    """Liens (quiz, coefficient) du leaderboard en base."""
    rows = db.execute(
        "SELECT quiz_id, coefficient FROM leaderboard_quizzes WHERE leaderboard_id = ?"
        " ORDER BY quiz_id",
        (id_lb,),
    ).fetchall()
    return [(int(r[0]), float(r[1])) for r in rows]


def compter(db: sqlite3.Connection, table: str) -> int:
    """Nombre de lignes d'une table."""
    return int(db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0])


# --- PUT /api/leaderboards/{id} -------------------------------------------------------------


def test_modification_nominale(
    client: TestClient, jeu: dict[str, int], headers_a: dict[str, str], db: sqlite3.Connection
) -> None:
    reponse = modifier(client, jeu["l1"], lies(jeu, q1=1, q2=2.5), headers_a)

    assert reponse.status_code == 200, reponse.text
    assert reponse.json() == {
        "idLeaderboard": jeu["l1"],
        "idCours": jeu["c1"],
        "nom": "Classement S1",
        "quizLies": [
            {"idQuiz": jeu["q1"], "titre": "Les bases du SQL", "coefficient": 1.0},
            {"idQuiz": jeu["q2"], "titre": "Q2", "coefficient": 2.5},
        ],
    }
    assert liens(db, jeu["l1"]) == [(jeu["q1"], 1.0), (jeu["q2"], 2.5)]
    titre = db.execute("SELECT title FROM leaderboards WHERE id = ?", (jeu["l1"],)).fetchone()[0]
    assert titre == "Classement S1"


def test_modification_remplace_les_quiz_et_coefficients(
    client: TestClient, jeu: dict[str, int], headers_a: dict[str, str], db: sqlite3.Connection
) -> None:
    assert modifier(client, jeu["l1"], lies(jeu, q1=1, q2=2), headers_a).status_code == 200

    reponse = modifier(client, jeu["l1"], lies(jeu, q2=3), headers_a)

    assert reponse.status_code == 200, reponse.text
    assert liens(db, jeu["l1"]) == [(jeu["q2"], 3.0)]


def test_nom_nettoye_des_espaces(
    client: TestClient, jeu: dict[str, int], headers_a: dict[str, str]
) -> None:
    reponse = modifier(client, jeu["l1"], {"nom": "  Final  ", "quizLies": []}, headers_a)

    assert reponse.json()["nom"] == "Final"


def test_a2_retrait_de_tous_les_quiz_garde_un_classement_vide(
    client: TestClient, jeu: dict[str, int], headers_a: dict[str, str], db: sqlite3.Connection
) -> None:
    assert modifier(client, jeu["l1"], lies(jeu, q1=1), headers_a).status_code == 200

    reponse = modifier(client, jeu["l1"], {"nom": "L1", "quizLies": []}, headers_a)

    assert reponse.status_code == 200, reponse.text
    assert reponse.json()["quizLies"] == []
    assert compter(db, "leaderboards") == 1
    assert liens(db, jeu["l1"]) == []


@pytest.mark.parametrize("nom", ["", "   ", None])
def test_400_nom_vide(
    client: TestClient,
    jeu: dict[str, int],
    headers_a: dict[str, str],
    db: sqlite3.Connection,
    nom: str | None,
) -> None:
    body = lies(jeu, q1=1)
    body["nom"] = nom

    payload = verifier_erreur(modifier(client, jeu["l1"], body, headers_a), 400, "VALIDATION")

    assert {"champ": "nom", "code": "CHAMP_OBLIGATOIRE", "message": "Ce champ est obligatoire"} in (
        payload["details"]
    )
    assert liens(db, jeu["l1"]) == []
    assert db.execute("SELECT title FROM leaderboards").fetchone()[0] == "L1"


@pytest.mark.parametrize("coefficient", [0, -1, -0.5])
def test_400_coefficient_inferieur_ou_egal_a_zero(
    client: TestClient,
    jeu: dict[str, int],
    headers_a: dict[str, str],
    db: sqlite3.Connection,
    coefficient: float,
) -> None:
    payload = verifier_erreur(
        modifier(client, jeu["l1"], lies(jeu, q1=1, q2=coefficient), headers_a), 400, "VALIDATION"
    )

    assert payload["details"] == [
        {
            "champ": "quizLies[1].coefficient",
            "code": "COEFFICIENT_INVALIDE",
            "message": "Le coefficient doit être supérieur à 0",
        }
    ]
    assert liens(db, jeu["l1"]) == []


@pytest.mark.parametrize(
    "body",
    [
        {"nom": "L1"},
        {"nom": "L1", "quizLies": "Q1"},
        {"nom": "L1", "quizLies": [{"idQuiz": 1}]},
        {"nom": "L1", "quizLies": [{"idQuiz": "1", "coefficient": 1}]},
        {"nom": "L1", "quizLies": [{"idQuiz": 1, "coefficient": "deux"}]},
        {"nom": 12, "quizLies": []},
        [],
    ],
)
def test_400_corps_mal_forme(
    client: TestClient, jeu: dict[str, int], headers_a: dict[str, str], body: Any
) -> None:
    verifier_erreur(modifier(client, jeu["l1"], body, headers_a), 400, "VALIDATION")


def test_400_json_invalide(
    client: TestClient, jeu: dict[str, int], headers_a: dict[str, str]
) -> None:
    reponse = client.put(
        f"/api/leaderboards/{jeu['l1']}",
        headers={**headers_a, "Content-Type": "application/json"},
        content=b"{pas du json",
    )

    verifier_erreur(reponse, 400, "VALIDATION")


def test_400_quiz_en_double(
    client: TestClient, jeu: dict[str, int], headers_a: dict[str, str]
) -> None:
    body = {
        "nom": "L1",
        "quizLies": [
            {"idQuiz": jeu["q1"], "coefficient": 1},
            {"idQuiz": jeu["q1"], "coefficient": 2},
        ],
    }

    payload = verifier_erreur(modifier(client, jeu["l1"], body, headers_a), 400, "VALIDATION")

    assert payload["details"][0]["code"] == "QUIZ_EN_DOUBLE"
    assert payload["details"][0]["champ"] == "quizLies[1].idQuiz"


def test_401_sans_session(client: TestClient, jeu: dict[str, int]) -> None:
    verifier_erreur(modifier(client, jeu["l1"], lies(jeu, q1=1), {}), 401, "NON_AUTHENTIFIE")


def test_403_leaderboard_d_un_autre_enseignant(
    client: TestClient, jeu: dict[str, int], headers_b: dict[str, str], db: sqlite3.Connection
) -> None:
    verifier_erreur(modifier(client, jeu["l1"], lies(jeu, qb=1), headers_b), 403, "ACCES_REFUSE")

    assert liens(db, jeu["l1"]) == []


def test_403_avant_la_validation_du_corps(
    client: TestClient, jeu: dict[str, int], headers_b: dict[str, str]
) -> None:
    verifier_erreur(modifier(client, jeu["l1"], {"nom": ""}, headers_b), 403, "ACCES_REFUSE")


def test_403_quiz_ajoute_d_un_autre_enseignant(
    client: TestClient, jeu: dict[str, int], headers_a: dict[str, str], db: sqlite3.Connection
) -> None:
    payload = verifier_erreur(
        modifier(client, jeu["l1"], lies(jeu, q1=1, qb=1), headers_a), 403, "ACCES_REFUSE"
    )

    assert "vos propres quiz" in payload["message"]
    assert liens(db, jeu["l1"]) == []


def test_404_leaderboard_introuvable(client: TestClient, headers_a: dict[str, str]) -> None:
    verifier_erreur(
        modifier(client, 999, {"nom": "L", "quizLies": []}, headers_a),
        404,
        "LEADERBOARD_INTROUVABLE",
    )


def test_404_quiz_ajoute_introuvable(
    client: TestClient, jeu: dict[str, int], headers_a: dict[str, str], db: sqlite3.Connection
) -> None:
    body = {"nom": "L1", "quizLies": [{"idQuiz": 999, "coefficient": 1}]}

    verifier_erreur(modifier(client, jeu["l1"], body, headers_a), 404, "QUIZ_INTROUVABLE")

    assert liens(db, jeu["l1"]) == []


def test_503_base_indisponible_a_l_ecriture(
    client: TestClient,
    jeu: dict[str, int],
    headers_a: dict[str, str],
    db: sqlite3.Connection,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def panne(*_args: Any, **_kwargs: Any) -> None:
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(LeaderboardRepository, "update_leaderboard", panne)

    reponse = modifier(client, jeu["l1"], lies(jeu, q1=1), headers_a)

    verifier_erreur(reponse, 503, "BDD_INDISPONIBLE")
    assert liens(db, jeu["l1"]) == []


# --- DELETE /api/leaderboards/{id} ----------------------------------------------------------


def supprimer(client: TestClient, id_lb: int, headers: dict[str, str]) -> Any:
    """DELETE /api/leaderboards/{id}."""
    return client.delete(f"/api/leaderboards/{id_lb}", headers=headers)


def test_suppression_nominale_garde_les_quiz_et_leurs_resultats(
    client: TestClient, jeu: dict[str, int], headers_a: dict[str, str], db: sqlite3.Connection
) -> None:
    assert modifier(client, jeu["l1"], lies(jeu, q1=1, q2=2), headers_a).status_code == 200
    # Une séance jouée sur Q1, avec une réponse.
    question = db.execute("SELECT id FROM questions WHERE quiz_id = ?", (jeu["q1"],)).fetchone()[0]
    session = db.execute(
        "INSERT INTO quiz_sessions (quiz_id, code, state, started_at) VALUES (?, 'ABC123', "
        "'TERMINEE', ?)",
        (jeu["q1"], utc_now()),
    ).lastrowid
    participant = db.execute(
        "INSERT INTO participants (session_id, pseudo, jeton, joined_at) VALUES (?, 'Lou', 'j', ?)",
        (session, utc_now()),
    ).lastrowid
    db.execute(
        "INSERT INTO reponses (participant_id, question_id, est_correcte, points, submitted_at)"
        " VALUES (?, ?, 1, 1000, ?)",
        (participant, question, utc_now()),
    )
    quiz_avant, questions_avant = compter(db, "quizzes"), compter(db, "questions")

    reponse = supprimer(client, jeu["l1"], headers_a)

    assert reponse.status_code == 204, reponse.text
    assert reponse.content == b""
    assert compter(db, "leaderboards") == 0
    assert compter(db, "leaderboard_quizzes") == 0
    assert compter(db, "quizzes") == quiz_avant
    assert compter(db, "questions") == questions_avant
    assert compter(db, "quiz_sessions") == 1
    assert compter(db, "reponses") == 1


def test_a1_suppression_retire_le_leaderboard_du_cours(
    client: TestClient, jeu: dict[str, int], headers_a: dict[str, str], db: sqlite3.Connection
) -> None:
    assert supprimer(client, jeu["l1"], headers_a).status_code == 204

    restantes = db.execute("SELECT type_element, id_quiz FROM insertions").fetchall()
    assert [(r[0], r[1]) for r in restantes] == [("QUIZ", jeu["q1"])]
    cours = client.get(f"/api/cours/{jeu['c1']}", headers=headers_a)
    assert cours.status_code == 200, cours.text
    assert [i["type"] for i in cours.json()["insertions"]] == ["QUIZ"]


def test_supprimer_un_quiz_le_retire_du_leaderboard(
    client: TestClient, jeu: dict[str, int], headers_a: dict[str, str], db: sqlite3.Connection
) -> None:
    assert modifier(client, jeu["l1"], lies(jeu, q1=1, q2=2), headers_a).status_code == 200

    assert client.delete(f"/api/quiz/{jeu['q2']}", headers=headers_a).status_code == 204

    assert liens(db, jeu["l1"]) == [(jeu["q1"], 1.0)]


def test_suppression_401_sans_session(
    client: TestClient, jeu: dict[str, int], db: sqlite3.Connection
) -> None:
    verifier_erreur(supprimer(client, jeu["l1"], {}), 401, "NON_AUTHENTIFIE")
    assert compter(db, "leaderboards") == 1


def test_suppression_403_autre_enseignant(
    client: TestClient, jeu: dict[str, int], headers_b: dict[str, str], db: sqlite3.Connection
) -> None:
    verifier_erreur(supprimer(client, jeu["l1"], headers_b), 403, "ACCES_REFUSE")
    assert compter(db, "leaderboards") == 1


def test_suppression_404_introuvable(
    client: TestClient, jeu: dict[str, int], headers_a: dict[str, str]
) -> None:
    assert supprimer(client, jeu["l1"], headers_a).status_code == 204

    verifier_erreur(supprimer(client, jeu["l1"], headers_a), 404, "LEADERBOARD_INTROUVABLE")


def test_suppression_409_pendant_la_presentation_du_cours(
    client: TestClient, jeu: dict[str, int], headers_a: dict[str, str], db: sqlite3.Connection
) -> None:
    assert client.get(f"/api/cours/{jeu['c1']}/presentation", headers=headers_a).status_code == 200

    verifier_erreur(supprimer(client, jeu["l1"], headers_a), 409, "COURS_VERROUILLE")
    assert compter(db, "leaderboards") == 1


def test_suppression_503_base_indisponible(
    client: TestClient,
    jeu: dict[str, int],
    headers_a: dict[str, str],
    db: sqlite3.Connection,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def panne(*_args: Any, **_kwargs: Any) -> None:
        raise sqlite3.OperationalError("disk I/O error")

    monkeypatch.setattr(LeaderboardRepository, "delete_leaderboard", panne)

    verifier_erreur(supprimer(client, jeu["l1"], headers_a), 503, "BDD_INDISPONIBLE")
    assert compter(db, "leaderboards") == 1
