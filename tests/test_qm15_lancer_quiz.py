"""QM-15 acceptance tests (CU2.2): launch a quiz from the course presentation.

Data set (cahier de recette §2): course C1 of teacher A, 6 pages; quiz Q1 after page 2 with
3 questions (QCM simple, QCM multiple, QCM simple) and empty quiz Q0 after page 3.
Plan: P1, P2, Q1 (position 3), P3, Q0 (position 5), P4, P5, P6.

Joining and answering (CU2.3 / CU2.4) have no route yet: participants and answers are seeded
through ``SessionRepository``, as in QM-40.
"""

import re
import sqlite3
from collections.abc import Callable
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.courses.records import CourseRecord, VersionRecord
from app.courses.repository import CourseRepository
from app.quizzes.repository import QuizRepository
from app.sessions import repository as sessions_repository
from app.quizzes.bareme import calculer_points
from app.sessions.bareme import qcm_est_correct
from app.sessions.repository import SessionRepository
from tests.conftest import TEACHER_A

POSITION_Q1 = 3
POSITION_Q0 = 5
CODE_PATTERN = re.compile(r"^[A-HJ-NP-Z2-9]{6}$")

QCM_SIMPLE = {
    "options": [
        {"id": "a", "libelle": "SELECT", "correcte": True},
        {"id": "b", "libelle": "DELETE", "correcte": False},
    ],
    "choixMultiple": False,
}
QCM_MULTIPLE = {
    "options": [
        {"id": "a", "libelle": "INSERT", "correcte": True},
        {"id": "b", "libelle": "UPDATE", "correcte": True},
        {"id": "c", "libelle": "SELECT", "correcte": False},
    ],
    "choixMultiple": True,
}


def q1_payload() -> dict[str, Any]:
    """Quiz Q1: QCM simple, QCM multiple, QCM simple, after page 2."""
    return {
        "titre": "Q1",
        "dureeDefaut": 30,
        "apresPage": 2,
        "questions": [
            {"type": "QCM", "enonce": "Lire des données ?", "duree": 30,
             "configuration": QCM_SIMPLE},
            {"type": "QCM", "enonce": "Écrire des données ?", "duree": 20,
             "configuration": QCM_MULTIPLE},
            {"type": "QCM", "enonce": "Encore lire ?", "duree": 10,
             "configuration": QCM_SIMPLE},
        ],
    }


@pytest.fixture
def make_c1(
    client: TestClient,
    db: sqlite3.Connection,
    seed_course: Callable[..., tuple[CourseRecord, VersionRecord]],
    headers_a: dict[str, str],
) -> Callable[[], dict[str, int]]:
    """Build a C1 course (Q1 + empty Q0) owned by teacher A."""

    def _make() -> dict[str, int]:
        course, version = seed_course(TEACHER_A, "C1", 6)
        created = client.post(f"/api/cours/{course.id}/quiz", headers=headers_a, json=q1_payload())
        assert created.status_code == 201, created.text
        q0 = QuizRepository(db).create_quiz(course.id, "Q0", 30)
        CourseRepository(db).add_insertion(
            course_id=course.id,
            version_id=version.id,
            item_type="QUIZ",
            item_id=q0,
            after_page=3,
            page_fingerprint=version.page_fingerprints[2],
        )
        return {"id": course.id, "q1": int(created.json()["idQuiz"]), "q0": q0}

    return _make


@pytest.fixture
def c1(make_c1: Callable[[], dict[str, int]]) -> dict[str, int]:
    """The C1 course of the data set."""
    return make_c1()


def presentation(course_id: int, suffix: str = "") -> str:
    """Presentation endpoint path."""
    return f"/api/cours/{course_id}/presentation{suffix}"


def go_to(client: TestClient, headers: dict[str, str], course_id: int, position: int) -> None:
    """Start the presentation and move to ``position``."""
    assert client.get(presentation(course_id), headers=headers).status_code == 200
    moved = client.put(presentation(course_id, "/position"), headers=headers,
                       json={"position": position})
    assert moved.status_code == 200, moved.text


def launch(client: TestClient, headers: dict[str, str], course_id: int) -> Any:
    """Click « Lancer le quiz » on the current presentation element."""
    return client.post(presentation(course_id, "/quiz/lancer"), headers=headers)


def launch_q1(client: TestClient, headers: dict[str, str], course: dict[str, int]) -> Any:
    """Go to Q1 and launch it; return the session part of the response."""
    go_to(client, headers, course["id"], POSITION_Q1)
    response = launch(client, headers, course["id"])
    assert response.status_code == 200, response.text
    return response.json()["session"]


def session_action(
    client: TestClient, headers: dict[str, str], session_id: int, action: str
) -> Any:
    """POST a teacher action on a session."""
    return client.post(f"/api/sessions/{session_id}/{action}", headers=headers)


def count_sessions(db: sqlite3.Connection) -> int:
    """Number of quiz sessions in the database."""
    return int(db.execute("SELECT COUNT(*) FROM quiz_sessions").fetchone()[0])


def first_question_id(db: sqlite3.Connection, quiz_id: int) -> int:
    """Id of question 1 of ``quiz_id``."""
    row = db.execute(
        "SELECT id FROM questions WHERE quiz_id = ? AND position = 1", (quiz_id,)
    ).fetchone()
    return int(row["id"])


# --- RL01 / RL02 : lancer, codes uniques -------------------------------------------------


def test_rl01_lancer(
    client: TestClient, headers_a: dict[str, str], c1: dict[str, int]
) -> None:
    go_to(client, headers_a, c1["id"], POSITION_Q1)
    response = launch(client, headers_a, c1["id"])

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["etat"] == "QUIZ_EN_COURS"
    session = body["session"]
    assert CODE_PATTERN.match(session["code"])
    assert session["lien"] == f"/rejoindre/{session['code']}"
    assert session["idQuiz"] == c1["q1"]
    assert session["etat"] == "SALLE_ATTENTE"
    assert session["nbParticipants"] == 0
    assert session["nbQuestions"] == 3
    assert session["questionCourante"] is None


def test_rl02_codes_uniques(
    client: TestClient, headers_a: dict[str, str], make_c1: Callable[[], dict[str, int]]
) -> None:
    first = launch_q1(client, headers_a, make_c1())
    second = launch_q1(client, headers_a, make_c1())

    assert first["idSession"] != second["idSession"]
    assert first["code"] != second["code"]


def test_rl02_code_deja_actif_est_regenere(
    client: TestClient,
    headers_a: dict[str, str],
    make_c1: Callable[[], dict[str, int]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    drawn = iter(["AAAAAA", "AAAAAA", "BBBBBB"])
    monkeypatch.setattr(sessions_repository, "generer_code", lambda: next(drawn))

    assert launch_q1(client, headers_a, make_c1())["code"] == "AAAAAA"
    assert launch_q1(client, headers_a, make_c1())["code"] == "BBBBBB"


# --- RL03 / RL04 : démarrer ---------------------------------------------------------------


def test_rl03_demarrer(
    client: TestClient, headers_a: dict[str, str], c1: dict[str, int], db: sqlite3.Connection
) -> None:
    session = launch_q1(client, headers_a, c1)
    repo = SessionRepository(db)
    repo.add_participant(session["idSession"], "Alice")
    repo.add_participant(session["idSession"], "Bob")

    response = session_action(client, headers_a, session["idSession"], "demarrer")

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["etat"] == "EN_COURS"
    assert body["nbParticipants"] == 2
    # QM-7 : l'enseignant démarre ensuite chaque question (questions/{id}/demarrer).
    assert body["questionCourante"] is None
    polled = client.get(f"/api/sessions/{session['idSession']}", headers=headers_a).json()
    assert polled["etat"] == "EN_COURS"


def test_rl04_aucun_participant(
    client: TestClient, headers_a: dict[str, str], c1: dict[str, int]
) -> None:
    session = launch_q1(client, headers_a, c1)

    response = session_action(client, headers_a, session["idSession"], "demarrer")

    assert response.status_code == 409
    assert response.json()["erreur"] == "AUCUN_PARTICIPANT"
    polled = client.get(f"/api/sessions/{session['idSession']}", headers=headers_a).json()
    assert polled["etat"] == "SALLE_ATTENTE"
    assert polled["questionCourante"] is None


# --- RL05 / RL06 : refus du lancement -----------------------------------------------------


def test_rl05_quiz_vide(
    client: TestClient, headers_a: dict[str, str], c1: dict[str, int], db: sqlite3.Connection
) -> None:
    go_to(client, headers_a, c1["id"], POSITION_Q0)

    response = launch(client, headers_a, c1["id"])

    assert response.status_code == 422
    assert response.json()["erreur"] == "QUIZ_INVALIDE"
    assert count_sessions(db) == 0
    state = client.get(presentation(c1["id"]), headers=headers_a).json()
    assert state["etat"] == "EN_PRESENTATION"


def test_rl06_page_qui_n_est_pas_un_quiz(
    client: TestClient, headers_a: dict[str, str], c1: dict[str, int], db: sqlite3.Connection
) -> None:
    go_to(client, headers_a, c1["id"], 1)

    response = launch(client, headers_a, c1["id"])

    assert response.status_code == 409
    assert response.json()["erreur"] == "PRESENTATION_ETAT_INVALIDE"
    assert count_sessions(db) == 0


# --- RL07 : droits ------------------------------------------------------------------------


def test_rl07_droits_lancement(
    client: TestClient,
    headers_a: dict[str, str],
    headers_b: dict[str, str],
    c1: dict[str, int],
    db: sqlite3.Connection,
) -> None:
    go_to(client, headers_a, c1["id"], POSITION_Q1)

    other = launch(client, headers_b, c1["id"])
    assert other.status_code == 403
    assert other.json()["erreur"] == "ACCES_REFUSE"
    anonymous = launch(client, {}, c1["id"])
    assert anonymous.status_code == 401
    assert anonymous.json()["erreur"] == "NON_AUTHENTIFIE"
    unknown = launch(client, headers_a, 9999)
    assert unknown.status_code == 404
    assert unknown.json()["erreur"] == "COURS_INTROUVABLE"
    assert count_sessions(db) == 0


SESSION_ROUTES = [
    ("GET", ""),
    ("POST", "/annuler"),
    ("POST", "/demarrer"),
    ("POST", "/question-suivante"),
]


@pytest.mark.parametrize(("method", "suffix"), SESSION_ROUTES)
def test_rl07_droits_session(
    client: TestClient,
    headers_a: dict[str, str],
    headers_b: dict[str, str],
    c1: dict[str, int],
    method: str,
    suffix: str,
) -> None:
    session = launch_q1(client, headers_a, c1)
    path = f"/api/sessions/{session['idSession']}{suffix}"

    other = client.request(method, path, headers=headers_b)
    assert other.status_code == 403
    assert other.json()["erreur"] == "ACCES_REFUSE"
    assert client.request(method, path).status_code == 401
    unknown = client.request(method, f"/api/sessions/9999{suffix}", headers=headers_a)
    assert unknown.status_code == 404
    assert unknown.json()["erreur"] == "SESSION_INTROUVABLE"
    polled = client.get(f"/api/sessions/{session['idSession']}", headers=headers_a).json()
    assert polled["etat"] == "SALLE_ATTENTE"


# --- RL08 : annuler en salle d'attente ----------------------------------------------------


def test_rl08_annuler_en_salle_d_attente(
    client: TestClient, headers_a: dict[str, str], c1: dict[str, int], db: sqlite3.Connection
) -> None:
    session = launch_q1(client, headers_a, c1)

    response = session_action(client, headers_a, session["idSession"], "annuler")

    assert response.status_code == 200, response.text
    assert response.json()["etat"] == "ANNULEE"
    assert SessionRepository(db).get_active_by_code(session["code"]) is None
    restart = session_action(client, headers_a, session["idSession"], "demarrer")
    assert restart.status_code == 409
    assert restart.json()["erreur"] == "SESSION_ETAT_INVALIDE"


def test_rl08_annuler_impossible_apres_le_demarrage(
    client: TestClient, headers_a: dict[str, str], c1: dict[str, int], db: sqlite3.Connection
) -> None:
    session = launch_q1(client, headers_a, c1)
    SessionRepository(db).add_participant(session["idSession"], "Alice")
    session_action(client, headers_a, session["idSession"], "demarrer")

    response = session_action(client, headers_a, session["idSession"], "annuler")

    assert response.status_code == 409
    assert response.json()["erreur"] == "SESSION_ETAT_INVALIDE"


# --- RL09 / RL10 : relancer ---------------------------------------------------------------


def test_rl09_quiz_deja_lance(
    client: TestClient, headers_a: dict[str, str], c1: dict[str, int], db: sqlite3.Connection
) -> None:
    first = launch_q1(client, headers_a, c1)
    SessionRepository(db).add_participant(first["idSession"], "Alice")
    session_action(client, headers_a, first["idSession"], "demarrer")

    again = launch(client, headers_a, c1["id"])

    assert again.status_code == 200, again.text
    session = again.json()["session"]
    assert session["idSession"] == first["idSession"]
    assert session["code"] == first["code"]
    assert session["etat"] == "EN_COURS"
    assert count_sessions(db) == 1


def test_rl10_quiz_deja_joue(
    client: TestClient, headers_a: dict[str, str], c1: dict[str, int], db: sqlite3.Connection
) -> None:
    first = launch_q1(client, headers_a, c1)
    repo = SessionRepository(db)
    alice = repo.add_participant(first["idSession"], "Alice")
    session_action(client, headers_a, first["idSession"], "demarrer")
    repo.enregistrer_reponse(alice.id, first_question_id(db, c1["q1"]), True, 900)
    for _ in range(3):
        session_action(client, headers_a, first["idSession"], "question-suivante")
    assert client.post(presentation(c1["id"], "/quiz/cloturer"), headers=headers_a).status_code \
        == 200

    again = launch(client, headers_a, c1["id"])

    assert again.status_code == 200, again.text
    session = again.json()["session"]
    assert session["idSession"] != first["idSession"]
    assert session["code"] != first["code"]
    assert session["etat"] == "SALLE_ATTENTE"
    previous = client.get(f"/api/sessions/{first['idSession']}", headers=headers_a).json()
    assert previous["etat"] == "TERMINEE"
    assert previous["classement"] == [{"rang": 1, "pseudo": "Alice", "score": 900}]


# --- RL13 : calcul des points -------------------------------------------------------------


def test_rl13_qcm_simple_juste() -> None:
    assert qcm_est_correct(QCM_SIMPLE, ["a"])


def test_rl13_qcm_multiple_toutes_les_bonnes_options() -> None:
    assert qcm_est_correct(QCM_MULTIPLE, ["b", "a"])


def test_rl13_qcm_multiple_partiel_est_faux() -> None:
    assert not qcm_est_correct(QCM_MULTIPLE, ["a"])
    assert not qcm_est_correct(QCM_MULTIPLE, ["a", "b", "c"])


def test_rl13_points_de_500_a_1000_plus_rapide_plus_de_points() -> None:
    assert calculer_points(1000, True, True, 0, 30) == 1000
    assert calculer_points(1000, True, True, 15, 30) == 750
    assert calculer_points(1000, True, True, 30, 30) == 500
    assert calculer_points(1000, True, True, 5, 30) > calculer_points(1000, True, True, 10, 30)


def test_rl13_zero_point_si_faux_ou_hors_temps() -> None:
    assert calculer_points(1000, True, False, 0, 30) == 0
    assert calculer_points(1000, True, True, 30.5, 30) == 0


# --- RL14 : fin du quiz -------------------------------------------------------------------


def test_rl14_fin_du_quiz_classement_final_avec_egalite(
    client: TestClient, headers_a: dict[str, str], c1: dict[str, int], db: sqlite3.Connection
) -> None:
    session = launch_q1(client, headers_a, c1)
    session_id = session["idSession"]
    repo = SessionRepository(db)
    joueurs = {pseudo: repo.add_participant(session_id, pseudo)
               for pseudo in ("Alice", "Bob", "Chloe", "David")}
    question_1 = first_question_id(db, c1["q1"])
    for pseudo, points in (("Alice", 1000), ("Bob", 700), ("Chloe", 700), ("David", 0)):
        repo.enregistrer_reponse(joueurs[pseudo].id, question_1, points > 0, points)

    assert session_action(client, headers_a, session_id, "demarrer").json()[
        "questionCourante"] is None
    for ordre in (1, 2, 3):
        body = session_action(client, headers_a, session_id, "question-suivante").json()
        assert body["etat"] == "EN_COURS"
        assert body["questionCourante"]["ordre"] == ordre
        assert body["classement"] == []

    final = session_action(client, headers_a, session_id, "question-suivante")

    assert final.status_code == 200, final.text
    body = final.json()
    assert body["etat"] == "TERMINEE"
    assert body["questionCourante"] is None
    assert [(line["rang"], line["pseudo"], line["score"]) for line in body["classement"]] == [
        (1, "Alice", 1000),
        (2, "Bob", 700),
        (2, "Chloe", 700),
        (4, "David", 0),
    ]
    after = session_action(client, headers_a, session_id, "question-suivante")
    assert after.status_code == 409


# --- Lien avec la présentation (QM-14) ----------------------------------------------------


def test_cloturer_le_quiz_annule_la_salle_d_attente(
    client: TestClient, headers_a: dict[str, str], c1: dict[str, int], db: sqlite3.Connection
) -> None:
    session = launch_q1(client, headers_a, c1)

    closed = client.post(presentation(c1["id"], "/quiz/cloturer"), headers=headers_a)

    assert closed.status_code == 200
    assert closed.json()["etat"] == "EN_PRESENTATION"
    polled = client.get(f"/api/sessions/{session['idSession']}", headers=headers_a).json()
    assert polled["etat"] == "ANNULEE"
    assert SessionRepository(db).get_active_by_code(session["code"]) is None


def test_terminer_la_presentation_termine_la_session_en_cours(
    client: TestClient, headers_a: dict[str, str], c1: dict[str, int], db: sqlite3.Connection
) -> None:
    session = launch_q1(client, headers_a, c1)
    SessionRepository(db).add_participant(session["idSession"], "Alice")
    session_action(client, headers_a, session["idSession"], "demarrer")

    finished = client.post(presentation(c1["id"], "/terminer"), headers=headers_a)

    assert finished.status_code == 200
    polled = client.get(f"/api/sessions/{session['idSession']}", headers=headers_a).json()
    assert polled["etat"] == "TERMINEE"
    assert polled["classement"] == [{"rang": 1, "pseudo": "Alice", "score": 0}]


def test_reprise_apres_interruption_revient_sur_le_quiz_en_cours(
    client: TestClient, headers_a: dict[str, str], c1: dict[str, int]
) -> None:
    session = launch_q1(client, headers_a, c1)
    client.post(presentation(c1["id"], "/interruption"), headers=headers_a)

    resumed = client.get(presentation(c1["id"]), headers=headers_a).json()

    assert resumed["etat"] == "QUIZ_EN_COURS"
    assert client.post(presentation(c1["id"], "/suivant"), headers=headers_a).status_code == 409
    again = launch(client, headers_a, c1["id"]).json()["session"]
    assert again["idSession"] == session["idSession"]
    client.post(presentation(c1["id"], "/quiz/cloturer"), headers=headers_a)
    polled = client.get(f"/api/sessions/{session['idSession']}", headers=headers_a).json()
    assert polled["etat"] == "ANNULEE"


def test_terminer_une_presentation_interrompue_ferme_la_session(
    client: TestClient, headers_a: dict[str, str], c1: dict[str, int], db: sqlite3.Connection
) -> None:
    first = launch_q1(client, headers_a, c1)
    client.post(presentation(c1["id"], "/interruption"), headers=headers_a)

    finished = client.post(presentation(c1["id"], "/terminer"), headers=headers_a)

    assert finished.status_code == 200
    assert SessionRepository(db).get_active_by_code(first["code"]) is None
    assert session_action(client, headers_a, first["idSession"], "demarrer").status_code == 409
    second = launch_q1(client, headers_a, c1)
    assert second["idSession"] != first["idSession"]


def test_reprise_apres_interruption_sans_session_revient_a_la_presentation(
    client: TestClient, headers_a: dict[str, str], c1: dict[str, int]
) -> None:
    go_to(client, headers_a, c1["id"], POSITION_Q1)
    client.post(presentation(c1["id"], "/interruption"), headers=headers_a)

    resumed = client.get(presentation(c1["id"]), headers=headers_a).json()

    assert resumed["etat"] == "EN_PRESENTATION"
