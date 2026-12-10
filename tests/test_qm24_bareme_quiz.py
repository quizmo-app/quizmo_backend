"""QM-24 acceptance tests: define a quiz's barème (type and points)."""

import json
import sqlite3
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.quizzes.bareme import (
    calculer_points,
    libre_est_correct,
    qcm_est_correct,
    relier_est_correct,
)


def url(quiz_id: int) -> str:
    """Barème endpoint path."""
    return f"/api/quiz/{quiz_id}/bareme"


def create_quiz(
    client: TestClient, headers: dict[str, str], course_id: int, questions: list[dict]
) -> int:
    """Create a quiz with arbitrary questions and return its id."""
    payload = {"titre": "Quiz", "dureeDefaut": 20, "apresPage": 2, "questions": questions}
    response = client.post(f"/api/cours/{course_id}/quiz", headers=headers, json=payload)
    assert response.status_code == 201, response.text
    return int(response.json()["idQuiz"])


def qcm(correct: bool = True) -> dict[str, Any]:
    """One QCM question with a single correct option."""
    return {
        "type": "QCM",
        "enonce": "Vrai ou faux ?",
        "duree": 20,
        "configuration": {
            "options": [
                {"id": "a", "libelle": "Vrai", "correcte": correct},
                {"id": "b", "libelle": "Faux", "correcte": False},
            ],
            "choixMultiple": False,
        },
    }


def libre_sans_reponse() -> dict[str, Any]:
    """A LIBRE question with no accepted answer (not graded): sondage-only material."""
    return {
        "type": "LIBRE",
        "enonce": "Votre avis ?",
        "duree": 20,
        "configuration": {"reponsesAcceptees": [], "sensibleCasse": False, "note": False},
    }


def bareme_payload(quiz_type: str, bonus_actif: bool, points: dict[int, int]) -> dict[str, Any]:
    """Build a PUT body from a mapping of idQuestion -> points."""
    return {
        "type": quiz_type,
        "bonusActif": bonus_actif,
        "questions": [{"idQuestion": qid, "points": pts} for qid, pts in points.items()],
    }


@pytest.fixture
def quiz(
    client: TestClient, headers_a: dict[str, str], seed_course: Any
) -> dict[str, Any]:
    """A 3-question Noté quiz: QCM, QCM, QCM (all gradable)."""
    course, _ = seed_course()
    quiz_id = create_quiz(client, headers_a, course.id, [qcm(), qcm(), qcm()])
    body = client.get(url(quiz_id), headers=headers_a).json()
    question_ids = [q["idQuestion"] for q in body["questions"]]
    return {"course_id": course.id, "quiz_id": quiz_id, "question_ids": question_ids}


# --- RB-01: default barème --------------------------------------------------------------


def test_rb01_bareme_par_defaut(
    client: TestClient, headers_a: dict[str, str], quiz: dict[str, Any]
) -> None:
    body = client.get(url(quiz["quiz_id"]), headers=headers_a).json()
    assert body["type"] == "NOTE"
    assert body["bonusActif"] is True
    assert all(q["points"] == 1000 for q in body["questions"])
    assert body["pointsMax"] == 3000


# --- RB-02: modifier les points ----------------------------------------------------------


def test_rb02_modifier_les_points(
    client: TestClient, headers_a: dict[str, str], quiz: dict[str, Any]
) -> None:
    q1, q2, q3 = quiz["question_ids"]
    payload = bareme_payload("NOTE", True, {q1: 1000, q2: 500, q3: 2000})
    response = client.put(url(quiz["quiz_id"]), headers=headers_a, json=payload)
    assert response.status_code == 200, response.text
    assert response.json()["pointsMax"] == 3500

    reloaded = client.get(url(quiz["quiz_id"]), headers=headers_a).json()
    assert {q["idQuestion"]: q["points"] for q in reloaded["questions"]} == {
        q1: 1000,
        q2: 500,
        q3: 2000,
    }


# --- RB-03: bornes acceptées --------------------------------------------------------------


@pytest.mark.parametrize("points", [0, 2000])
def test_rb03_bornes_acceptees(
    client: TestClient, headers_a: dict[str, str], quiz: dict[str, Any], points: int
) -> None:
    q1, q2, q3 = quiz["question_ids"]
    payload = bareme_payload("NOTE", True, {q1: points, q2: 1000, q3: 1000})
    response = client.put(url(quiz["quiz_id"]), headers=headers_a, json=payload)
    assert response.status_code == 200, response.text
    assert response.json()["questions"][0]["points"] == points


# --- RB-04: valeurs refusées ---------------------------------------------------------------


@pytest.mark.parametrize("bad_points", [-5, 2001, 12.5])
def test_rb04_points_refuses(
    client: TestClient, headers_a: dict[str, str], quiz: dict[str, Any], bad_points: float
) -> None:
    q1, q2, q3 = quiz["question_ids"]
    points = {q1: bad_points, q2: 1000, q3: 1000}
    payload = bareme_payload("NOTE", True, points)  # type: ignore[arg-type]
    response = client.put(url(quiz["quiz_id"]), headers=headers_a, json=payload)
    assert response.status_code == 400, response.text
    assert response.json()["erreur"] == "VALIDATION"

    unchanged = client.get(url(quiz["quiz_id"]), headers=headers_a).json()
    assert all(q["points"] == 1000 for q in unchanged["questions"])


def test_rb04_type_refuse(
    client: TestClient, headers_a: dict[str, str], quiz: dict[str, Any]
) -> None:
    q1, q2, q3 = quiz["question_ids"]
    payload = bareme_payload("EXAMEN", True, {q1: 1000, q2: 1000, q3: 1000})
    response = client.put(url(quiz["quiz_id"]), headers=headers_a, json=payload)
    assert response.status_code == 400, response.text
    assert response.json()["erreur"] == "VALIDATION"


# --- RB-05: question d'un autre quiz --------------------------------------------------------


def test_rb05_question_d_un_autre_quiz(
    client: TestClient, headers_a: dict[str, str], quiz: dict[str, Any], seed_course: Any
) -> None:
    other_course, _ = seed_course(title="Autre cours")
    other_quiz_id = create_quiz(client, headers_a, other_course.id, [qcm()])
    other_question_id = client.get(url(other_quiz_id), headers=headers_a).json()["questions"][0][
        "idQuestion"
    ]

    q1, _, q3 = quiz["question_ids"]
    payload = bareme_payload("NOTE", True, {q1: 1000, other_question_id: 1000, q3: 1000})
    response = client.put(url(quiz["quiz_id"]), headers=headers_a, json=payload)
    assert response.status_code == 400, response.text
    assert response.json()["erreur"] == "VALIDATION"

    unchanged = client.get(url(quiz["quiz_id"]), headers=headers_a).json()
    assert all(q["points"] == 1000 for q in unchanged["questions"])


def test_rb05_bareme_incomplet(
    client: TestClient, headers_a: dict[str, str], quiz: dict[str, Any]
) -> None:
    q1, q2, _ = quiz["question_ids"]
    payload = bareme_payload("NOTE", True, {q1: 1000, q2: 1000})
    response = client.put(url(quiz["quiz_id"]), headers=headers_a, json=payload)
    assert response.status_code == 400, response.text
    assert response.json()["erreur"] == "VALIDATION"


# --- RB-06: passer en Sondage ----------------------------------------------------------------


def test_rb06_passer_en_sondage_masque_points_et_bonus(
    client: TestClient, headers_a: dict[str, str], quiz: dict[str, Any]
) -> None:
    q1, q2, q3 = quiz["question_ids"]
    payload = bareme_payload("SONDAGE", True, {q1: 1000, q2: 1000, q3: 1000})
    response = client.put(url(quiz["quiz_id"]), headers=headers_a, json=payload)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["type"] == "SONDAGE"
    assert body["bonusActif"] is None
    assert body["pointsMax"] is None
    assert all(q["points"] is None for q in body["questions"])


def test_rb06_bonnes_reponses_conservees_en_base(
    client: TestClient, headers_a: dict[str, str], quiz: dict[str, Any], db: sqlite3.Connection
) -> None:
    q1, q2, q3 = quiz["question_ids"]
    client.put(
        url(quiz["quiz_id"]),
        headers=headers_a,
        json=bareme_payload("SONDAGE", True, {q1: 1000, q2: 1000, q3: 1000}),
    )
    row = db.execute("SELECT configuration FROM questions WHERE id = ?", (q1,)).fetchone()
    assert json.loads(row["configuration"])["options"][0]["correcte"] is True


# --- RB-07 / RB-08: Sondage -> Noté sans/avec bonne réponse -------------------------------


def test_rb07_sondage_vers_note_sans_bonne_reponse(
    client: TestClient, headers_a: dict[str, str], seed_course: Any
) -> None:
    course, _ = seed_course()
    questions = [libre_sans_reponse(), libre_sans_reponse()]
    quiz_id = create_quiz(client, headers_a, course.id, questions)
    body = client.get(url(quiz_id), headers=headers_a).json()
    ids = [q["idQuestion"] for q in body["questions"]]

    payload = bareme_payload("NOTE", True, {ids[0]: 1000, ids[1]: 1000})
    response = client.put(url(quiz_id), headers=headers_a, json=payload)
    assert response.status_code == 422, response.text
    assert response.json()["erreur"] == "QUESTIONS_SANS_BONNE_REPONSE"
    assert set(response.json()["questions"]) == set(ids)

    unchanged = client.get(url(quiz_id), headers=headers_a).json()
    assert unchanged["type"] == "NOTE"  # never switched to Sondage in this test


def test_rb08_correction_apres_422(
    client: TestClient, headers_a: dict[str, str], seed_course: Any, db: sqlite3.Connection
) -> None:
    course, _ = seed_course()
    quiz_id = create_quiz(client, headers_a, course.id, [libre_sans_reponse()])
    question_id = client.get(url(quiz_id), headers=headers_a).json()["questions"][0]["idQuestion"]

    refused = client.put(
        url(quiz_id), headers=headers_a, json=bareme_payload("NOTE", True, {question_id: 1000})
    )
    assert refused.status_code == 422, refused.text

    config = {"reponsesAcceptees": ["42"], "sensibleCasse": False, "note": True}
    db.execute(
        "UPDATE questions SET configuration = ? WHERE id = ?",
        (json.dumps(config), question_id),
    )

    accepted = client.put(
        url(quiz_id), headers=headers_a, json=bareme_payload("NOTE", True, {question_id: 1000})
    )
    assert accepted.status_code == 200, accepted.text
    assert accepted.json()["type"] == "NOTE"


# --- RB-09: séance en cours ----------------------------------------------------------------


def test_rb09_seance_en_cours(
    client: TestClient, headers_a: dict[str, str], bdd_course: dict[str, int]
) -> None:
    client.get(f"/api/cours/{bdd_course['id']}/presentation", headers=headers_a)
    client.put(
        f"/api/cours/{bdd_course['id']}/presentation/position",
        headers=headers_a,
        json={"position": 5},
    )
    client.post(f"/api/cours/{bdd_course['id']}/presentation/quiz/lancer", headers=headers_a)

    quiz_id = bdd_course["quiz_id"]
    body = client.get(url(quiz_id), headers=headers_a).json()
    question_id = body["questions"][0]["idQuestion"]
    response = client.put(
        url(quiz_id), headers=headers_a, json=bareme_payload("NOTE", True, {question_id: 1500})
    )
    assert response.status_code == 409, response.text
    assert response.json()["erreur"] == "QUIZ_EN_SEANCE"

    unchanged = client.get(url(quiz_id), headers=headers_a).json()
    assert unchanged["questions"][0]["points"] == 1000


# --- RB-11 / RB-12 / RB-13: calcul des points (bareme.py) ---------------------------------


@pytest.mark.parametrize(
    ("secondes_ecoulees", "attendu"),
    [(0, 1000), (10, 750), (20, 500)],
)
def test_rb11_calcul_avec_bonus(secondes_ecoulees: float, attendu: int) -> None:
    assert calculer_points(1000, True, True, secondes_ecoulees, 20) == attendu


def test_rb12_calcul_sans_bonus() -> None:
    assert calculer_points(1000, False, True, 15, 20) == 1000


def test_rb13_qcm_multiple_partiellement_juste_vaut_zero() -> None:
    configuration = {
        "options": [
            {"id": "a", "correcte": True},
            {"id": "b", "correcte": True},
            {"id": "c", "correcte": False},
        ]
    }
    assert qcm_est_correct(configuration, {"a"}) is False
    assert calculer_points(1000, True, False, 5, 20) == 0


def test_rb13_relier_avec_une_paire_fausse_vaut_zero() -> None:
    configuration = {
        "paires": [
            {"gauche": "INSERT", "droite": "Ajouter"},
            {"gauche": "UPDATE", "droite": "Modifier"},
        ]
    }
    assert relier_est_correct(configuration, {"INSERT": "Ajouter", "UPDATE": "Mauvaise"}) is False


def test_rb13_libre_o_n_accepte_sans_tenir_compte_de_la_casse() -> None:
    configuration = {"reponsesAcceptees": ["o(n)"], "sensibleCasse": False}
    assert libre_est_correct(configuration, "O(N)") is True


# --- RB-15: droits -----------------------------------------------------------------------


def test_rb15_autre_enseignant(
    client: TestClient, headers_b: dict[str, str], quiz: dict[str, Any]
) -> None:
    payload = bareme_payload("NOTE", True, {qid: 1000 for qid in quiz["question_ids"]})
    response = client.put(url(quiz["quiz_id"]), headers=headers_b, json=payload)
    assert response.status_code == 403
    assert response.json()["erreur"] == "ACCES_REFUSE"


def test_rb15_sans_jeton(client: TestClient, quiz: dict[str, Any]) -> None:
    payload = bareme_payload("NOTE", True, {qid: 1000 for qid in quiz["question_ids"]})
    response = client.put(url(quiz["quiz_id"]), json=payload)
    assert response.status_code == 401


def test_rb15_quiz_introuvable(client: TestClient, headers_a: dict[str, str]) -> None:
    response = client.put(url(9999), headers=headers_a, json=bareme_payload("NOTE", True, {}))
    assert response.status_code == 404
    assert response.json()["erreur"] == "QUIZ_INTROUVABLE"


def test_rb15_lecture_quiz_introuvable(client: TestClient, headers_a: dict[str, str]) -> None:
    response = client.get(url(9999), headers=headers_a)
    assert response.status_code == 404
