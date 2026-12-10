"""QM-7 acceptance tests: drive a question of a live quiz (start, answers, close, results).

Data set (cahier de recette §2): teacher A owns course C1 (4 pages) with quiz Q1 after page 2:
3 QCM questions of 20 s; question 1 has an image. Session opened and started with students
Alice and Bob (joining has no route yet: participants are seeded through ``SessionRepository``).
Live events are read on the session WebSocket ``/api/sessions/{id}/ws``.
"""

import sqlite3
import time
from collections.abc import Callable, Iterator
from contextlib import ExitStack
from datetime import datetime, timedelta, timezone
from typing import Any

import pytest
from fastapi.testclient import TestClient
from starlette.testclient import WebSocketTestSession
from starlette.websockets import WebSocketDisconnect

from app.courses.records import CourseRecord, VersionRecord
from app.medias.repository import MediaRepository
from app.quizzes.bareme import calculer_points
from app.sessions.bareme import choix_valides
from app.sessions.repository import ParticipantRecord, SessionRepository
from tests.conftest import TEACHER_A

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
IMAGE_UUID = "0f8fad5b-d9cb-469f-a165-70867728950e"


def q1_payload() -> dict[str, Any]:
    """Quiz Q1: 3 QCM questions of 20 s after page 2."""
    questions = [
        {"type": "QCM", "enonce": enonce, "duree": 20, "configuration": configuration}
        for enonce, configuration in (
            ("Lire des données ?", QCM_SIMPLE),
            ("Écrire des données ?", QCM_MULTIPLE),
            ("Encore lire ?", QCM_SIMPLE),
        )
    ]
    return {"titre": "Q1", "dureeDefaut": 20, "apresPage": 2, "questions": questions}


class Seance:
    """A started session of Q1 with its students and question ids."""

    def __init__(
        self,
        id_session: int,
        questions: list[int],
        etudiants: dict[str, ParticipantRecord],
    ) -> None:
        self.id = id_session
        self.questions = questions
        self.etudiants = etudiants

    def url(self, suffix: str = "") -> str:
        """Session endpoint path."""
        return f"/api/sessions/{self.id}{suffix}"

    def question(self, ordre: int, action: str) -> str:
        """``questions/{id}/demarrer`` or ``/clore`` path of question ``ordre``."""
        return self.url(f"/questions/{self.questions[ordre - 1]}/{action}")


@pytest.fixture
def make_seance(
    client: TestClient,
    db: sqlite3.Connection,
    seed_course: Callable[..., tuple[CourseRecord, VersionRecord]],
    headers_a: dict[str, str],
) -> Callable[..., Seance]:
    """Launch Q1 from the presentation, seed the students and start the session."""

    def _make(pseudos: tuple[str, ...] = ("Alice", "Bob")) -> Seance:
        course, _ = seed_course(TEACHER_A, "C1", 4)
        created = client.post(f"/api/cours/{course.id}/quiz", headers=headers_a, json=q1_payload())
        assert created.status_code == 201, created.text
        quiz_id = int(created.json()["idQuiz"])
        questions = [
            int(row["id"])
            for row in db.execute(
                "SELECT id FROM questions WHERE quiz_id = ? ORDER BY position", (quiz_id,)
            )
        ]
        medias = MediaRepository(db)
        medias.associer(questions[0], medias.creer(IMAGE_UUID, "image/png").id)
        presentation = f"/api/cours/{course.id}/presentation"
        assert client.get(presentation, headers=headers_a).status_code == 200
        client.put(f"{presentation}/position", headers=headers_a, json={"position": 3})
        launched = client.post(f"{presentation}/quiz/lancer", headers=headers_a)
        assert launched.status_code == 200, launched.text
        id_session = int(launched.json()["session"]["idSession"])
        repo = SessionRepository(db)
        etudiants = {pseudo: repo.add_participant(id_session, pseudo) for pseudo in pseudos}
        started = client.post(f"/api/sessions/{id_session}/demarrer", headers=headers_a)
        assert started.status_code == 200, started.text
        return Seance(id_session, questions, etudiants)

    return _make


@pytest.fixture
def seance(make_seance: Callable[..., Seance]) -> Seance:
    """Started session of Q1 with Alice and Bob."""
    return make_seance()


@pytest.fixture
def connexions(
    client: TestClient, headers_a: dict[str, str], seance: Seance
) -> Iterator[dict[str, WebSocketTestSession]]:
    """WebSockets of the teacher (``prof``) and of each student, by pseudo."""
    with ExitStack() as stack:
        sockets = {"prof": stack.enter_context(
            client.websocket_connect(seance.url("/ws"), headers=headers_a))}
        for pseudo, participant in seance.etudiants.items():
            sockets[pseudo] = stack.enter_context(
                client.websocket_connect(seance.url(f"/ws?jeton={participant.jeton}"))
            )
        yield sockets


OPPOSES = {
    "reponse:refusee": "reponse:accuseReception",
    "reponse:accuseReception": "reponse:refusee",
}


def attendre(ws: WebSocketTestSession, type_evenement: str) -> dict[str, Any]:
    """Read messages until one of ``type_evenement`` arrives; return its ``donnees``.

    Fails at once on the opposite answer outcome instead of waiting forever.
    """
    while True:
        recu = ws.receive_json()
        assert recu["type"] != OPPOSES.get(type_evenement), recu
        if recu["type"] == type_evenement:
            return dict(recu["donnees"])


def repondre(ws: WebSocketTestSession, id_question: int, choix: list[str], **extra: Any) -> None:
    """Send ``reponse:envoyer``."""
    ws.send_json(
        {"type": "reponse:envoyer", "donnees": {"idQuestion": id_question, "choix": choix, **extra}}
    )


def reculer_chrono(db: sqlite3.Connection, seance: Seance, secondes: float) -> None:
    """Pretend the current question opened ``secondes`` ago on the server clock."""
    ouverte = datetime.now(timezone.utc) - timedelta(seconds=secondes)
    db.execute(
        "UPDATE quiz_sessions SET question_ouverte_le = ? WHERE id = ?",
        (ouverte.isoformat(), seance.id),
    )


def points_de(db: sqlite3.Connection, participant: ParticipantRecord) -> list[int]:
    """Points of every answer of ``participant``."""
    rows = db.execute("SELECT points FROM reponses WHERE participant_id = ?", (participant.id,))
    return [int(row["points"]) for row in rows]


# --- RP01 : démarrer une question -----------------------------------------------------------


def test_rp01_demarrer_une_question(
    client: TestClient,
    headers_a: dict[str, str],
    seance: Seance,
    connexions: dict[str, WebSocketTestSession],
) -> None:
    response = client.post(seance.question(1, "demarrer"), headers=headers_a)

    assert response.status_code == 200, response.text
    question = response.json()["questionCourante"]
    assert (question["ordre"], question["etat"]) == (1, "EN_COURS")
    for ws in connexions.values():
        debut = attendre(ws, "question:debut")
        assert debut["idQuestion"] == seance.questions[0]
        assert debut["enonce"] == "Lire des données ?"
        assert debut["choix"] == [{"id": "a", "libelle": "SELECT"},
                                  {"id": "b", "libelle": "DELETE"}]
        assert debut["image"]["urlRelative"] == f"/api/medias/{IMAGE_UUID}"
        assert debut["duree"] == 20
        assert 19 < debut["tempsRestant"] <= 20


# --- RP02 à RP05 : réponses -----------------------------------------------------------------


def test_rp02_repondre_dans_le_temps(
    client: TestClient,
    headers_a: dict[str, str],
    seance: Seance,
    connexions: dict[str, WebSocketTestSession],
) -> None:
    client.post(seance.question(1, "demarrer"), headers=headers_a)

    repondre(connexions["Alice"], seance.questions[0], ["a"])

    assert attendre(connexions["Alice"], "reponse:accuseReception") == {
        "idQuestion": seance.questions[0]
    }
    assert attendre(connexions["prof"], "compteur:maj") == {
        "idQuestion": seance.questions[0], "nbReponses": 1, "nbParticipants": 2
    }


def test_rp03_doublon(
    client: TestClient,
    headers_a: dict[str, str],
    db: sqlite3.Connection,
    seance: Seance,
    connexions: dict[str, WebSocketTestSession],
) -> None:
    client.post(seance.question(1, "demarrer"), headers=headers_a)
    alice = connexions["Alice"]
    repondre(alice, seance.questions[0], ["a"])
    attendre(alice, "reponse:accuseReception")
    score = points_de(db, seance.etudiants["Alice"])

    repondre(alice, seance.questions[0], ["b"])

    refus = attendre(alice, "reponse:refusee")
    assert refus["erreur"] == "REPONSE_DEJA_ENVOYEE"
    assert refus["message"]
    assert points_de(db, seance.etudiants["Alice"]) == score


def test_rp04_reponse_tardive_apres_le_chrono(
    client: TestClient,
    headers_a: dict[str, str],
    db: sqlite3.Connection,
    seance: Seance,
    connexions: dict[str, WebSocketTestSession],
) -> None:
    client.post(seance.question(1, "demarrer"), headers=headers_a)
    reculer_chrono(db, seance, 20.5)

    repondre(connexions["Alice"], seance.questions[0], ["a"])

    assert attendre(connexions["Alice"], "reponse:refusee")["erreur"] == "REPONSE_HORS_DELAI"
    assert points_de(db, seance.etudiants["Alice"]) == []


def test_rp04_reponse_tardive_apres_la_cloture(
    client: TestClient,
    headers_a: dict[str, str],
    db: sqlite3.Connection,
    seance: Seance,
    connexions: dict[str, WebSocketTestSession],
) -> None:
    client.post(seance.question(1, "demarrer"), headers=headers_a)
    client.post(seance.question(1, "clore"), headers=headers_a)

    repondre(connexions["Bob"], seance.questions[0], ["a"])

    assert attendre(connexions["Bob"], "reponse:refusee")["erreur"] == "REPONSE_HORS_DELAI"
    assert points_de(db, seance.etudiants["Bob"]) == []


def test_rp05_horloge_serveur(
    client: TestClient,
    headers_a: dict[str, str],
    db: sqlite3.Connection,
    seance: Seance,
    connexions: dict[str, WebSocketTestSession],
) -> None:
    client.post(seance.question(1, "demarrer"), headers=headers_a)
    reculer_chrono(db, seance, 10)
    telephone_en_avance = (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat()

    repondre(connexions["Alice"], seance.questions[0], ["a"], envoyeLe=telephone_en_avance)

    attendre(connexions["Alice"], "reponse:accuseReception")
    [points] = points_de(db, seance.etudiants["Alice"])
    assert calculer_points(1000, True, True, 11, 20) <= points <= calculer_points(
        1000, True, True, 10, 20
    )


def appliquer_bareme(
    db: sqlite3.Connection, seance: Seance, mode: str, bonus: bool, points: int
) -> None:
    """Set the barème of the session's quiz (QM-24), as the teacher did before launching it."""
    db.execute(
        "UPDATE quizzes SET mode = ?, bonus_actif = ?"
        " WHERE id = (SELECT quiz_id FROM questions WHERE id = ?)",
        (mode, 1 if bonus else 0, seance.questions[0]),
    )
    db.execute("UPDATE questions SET points = ? WHERE id = ?", (points, seance.questions[0]))


@pytest.mark.parametrize(
    ("mode", "bonus", "points_question", "secondes", "attendu"),
    [
        ("NOTE", False, 500, 10, 500),  # RB-12 : sans bonus, les points de la question
        ("NOTE", True, 2000, 10, 1500),  # RB-11 : bonus sur les points de la question
        ("NOTE", True, 0, 0, 0),  # RB-03 : question à 0 point non notée
        ("SONDAGE", True, 1000, 0, 0),  # RB-14 : un sondage ne rapporte aucun point
    ],
)
def test_qm24_points_selon_le_bareme(
    client: TestClient,
    headers_a: dict[str, str],
    db: sqlite3.Connection,
    seance: Seance,
    connexions: dict[str, WebSocketTestSession],
    mode: str,
    bonus: bool,
    points_question: int,
    secondes: float,
    attendu: int,
) -> None:
    appliquer_bareme(db, seance, mode, bonus, points_question)
    client.post(seance.question(1, "demarrer"), headers=headers_a)
    reculer_chrono(db, seance, secondes)

    repondre(connexions["Alice"], seance.questions[0], ["a"])

    attendre(connexions["Alice"], "reponse:accuseReception")
    [points] = points_de(db, seance.etudiants["Alice"])
    assert abs(points - attendu) <= 1  # le chrono avance de quelques ms pendant l'envoi


def lire_jusqu_a(
    ws: WebSocketTestSession, type_evenement: str
) -> tuple[list[str], dict[str, Any]]:
    """Types of the messages read until ``type_evenement`` (included), and its ``donnees``."""
    types: list[str] = []
    while True:
        recu = ws.receive_json()
        types.append(str(recu["type"]))
        if recu["type"] == type_evenement:
            return types, dict(recu["donnees"])


def test_qm24_rb14_sondage_sans_bonne_reponse_ni_classement(
    client: TestClient,
    headers_a: dict[str, str],
    db: sqlite3.Connection,
    seance: Seance,
    connexions: dict[str, WebSocketTestSession],
) -> None:
    appliquer_bareme(db, seance, "SONDAGE", True, 1000)
    client.post(seance.question(1, "demarrer"), headers=headers_a)
    repondre(connexions["Alice"], seance.questions[0], ["a"])
    attendre(connexions["Alice"], "reponse:accuseReception")

    client.post(seance.question(1, "clore"), headers=headers_a)

    prof = attendre(connexions["prof"], "question:fin")
    assert (prof["sondage"], prof["bonneReponse"]) == (True, [])
    assert [(r["id"], r["correcte"], r["nbReponses"]) for r in prof["repartition"]] == [
        ("a", False, 1), ("b", False, 0)
    ]
    alice = attendre(connexions["Alice"], "question:fin")
    assert (alice["sondage"], alice["bonneReponse"], alice["aRepondu"]) == (True, [], True)
    assert (alice["estCorrecte"], alice["pointsGagnes"], alice["scoreTotal"]) == (False, 0, 0)

    # Aucun classement entre les questions...
    client.post(seance.question(2, "demarrer"), headers=headers_a)
    for ws in connexions.values():
        types, _ = lire_jusqu_a(ws, "question:debut")
        assert "classement:maj" not in types
    client.post(seance.question(2, "clore"), headers=headers_a)
    client.post(seance.question(3, "demarrer"), headers=headers_a)
    client.post(seance.question(3, "clore"), headers=headers_a)

    # ... ni à la fin : la séance se termine avec un podium vide.
    final = client.post(seance.url("/question-suivante"), headers=headers_a)

    assert (final.json()["etat"], final.json()["classement"]) == ("TERMINEE", [])
    for ws in connexions.values():
        types, fin = lire_jusqu_a(ws, "session:fin")
        assert "classement:maj" not in types
        assert fin["classement"] == []
    assert client.get(seance.url(), headers=headers_a).json()["classement"] == []


# --- RP06 / RP07 : clôture et résultats -----------------------------------------------------


def verifier_resultats(connexions: dict[str, WebSocketTestSession], seance: Seance) -> None:
    """Alice answered right, Bob did not answer: results of question 1 (RP06)."""
    prof = attendre(connexions["prof"], "question:fin")
    assert prof["sondage"] is False
    assert prof["bonneReponse"] == ["a"]
    assert prof["repartition"] == [
        {"id": "a", "libelle": "SELECT", "correcte": True, "nbReponses": 1},
        {"id": "b", "libelle": "DELETE", "correcte": False, "nbReponses": 0},
    ]
    assert (prof["nbReponses"], prof["nbParticipants"]) == (1, 2)
    alice = attendre(connexions["Alice"], "question:fin")
    assert (alice["aRepondu"], alice["estCorrecte"]) == (True, True)
    assert 500 <= alice["pointsGagnes"] <= 1000
    assert alice["scoreTotal"] == alice["pointsGagnes"]
    bob = attendre(connexions["Bob"], "question:fin")
    assert (bob["aRepondu"], bob["estCorrecte"], bob["pointsGagnes"], bob["scoreTotal"]) == (
        False, False, 0, 0
    )
    assert bob["bonneReponse"] == ["a"]
    assert seance.questions[0] == prof["idQuestion"] == alice["idQuestion"] == bob["idQuestion"]


def test_rp06_fin_du_chrono(
    client: TestClient,
    headers_a: dict[str, str],
    db: sqlite3.Connection,
    seance: Seance,
    connexions: dict[str, WebSocketTestSession],
) -> None:
    db.execute("UPDATE questions SET duration = 1 WHERE id = ?", (seance.questions[0],))
    client.post(seance.question(1, "demarrer"), headers=headers_a)
    repondre(connexions["Alice"], seance.questions[0], ["a"])

    verifier_resultats(connexions, seance)  # attend la fin du chrono serveur (1 s)

    etat = client.get(seance.url(), headers=headers_a).json()
    assert etat["questionCourante"]["etat"] == "CLOSE"


def test_rp07_cloture_anticipee(
    client: TestClient,
    headers_a: dict[str, str],
    seance: Seance,
    connexions: dict[str, WebSocketTestSession],
) -> None:
    client.post(seance.question(1, "demarrer"), headers=headers_a)
    repondre(connexions["Alice"], seance.questions[0], ["a"])
    attendre(connexions["Alice"], "reponse:accuseReception")

    started = time.perf_counter()
    response = client.post(seance.question(1, "clore"), headers=headers_a)

    assert response.status_code == 200, response.text
    assert response.json()["questionCourante"]["etat"] == "CLOSE"
    verifier_resultats(connexions, seance)
    assert time.perf_counter() - started < 5  # sans attendre les 20 s du chrono


# --- RP08 / RP09 : points et classement -----------------------------------------------------


def test_rp08_points_degressifs(
    client: TestClient,
    headers_a: dict[str, str],
    db: sqlite3.Connection,
    make_seance: Callable[..., Seance],
) -> None:
    seance = make_seance(("Rapide", "Lent", "Faux"))
    jetons = {pseudo: p.jeton for pseudo, p in seance.etudiants.items()}
    client.post(seance.question(1, "demarrer"), headers=headers_a)
    with ExitStack() as stack:
        ws = {pseudo: stack.enter_context(client.websocket_connect(seance.url(f"/ws?jeton={j}")))
              for pseudo, j in jetons.items()}
        for pseudo, choix in (("Rapide", ["a"]), ("Faux", ["b"])):
            repondre(ws[pseudo], seance.questions[0], choix)
            attendre(ws[pseudo], "reponse:accuseReception")
        reculer_chrono(db, seance, 15)
        repondre(ws["Lent"], seance.questions[0], ["a"])
        attendre(ws["Lent"], "reponse:accuseReception")

    [rapide], [lent], [faux] = (points_de(db, seance.etudiants[p]) for p in jetons)
    assert 1000 >= rapide > lent > 0
    assert faux == 0


def test_rp09_classement_mis_a_jour(
    client: TestClient,
    headers_a: dict[str, str],
    seance: Seance,
    connexions: dict[str, WebSocketTestSession],
) -> None:
    client.post(seance.question(1, "demarrer"), headers=headers_a)
    repondre(connexions["Bob"], seance.questions[0], ["a"])
    attendre(connexions["Bob"], "reponse:accuseReception")

    client.post(seance.question(1, "clore"), headers=headers_a)

    for ws in connexions.values():
        classement = attendre(ws, "classement:maj")["classement"]
        assert [(ligne["rang"], ligne["pseudo"]) for ligne in classement] == [
            (1, "Bob"), (2, "Alice")
        ]
        assert classement[0]["score"] > 0 == classement[1]["score"]


# --- RP10 / RP11 : transitions et droits ----------------------------------------------------


def test_rp10_transition_invalide(
    client: TestClient, headers_a: dict[str, str], seance: Seance
) -> None:
    assert client.post(seance.question(1, "demarrer"), headers=headers_a).status_code == 200

    en_cours = client.post(seance.question(1, "demarrer"), headers=headers_a)
    assert en_cours.status_code == 409
    assert en_cours.json()["erreur"] == "SESSION_ETAT_INVALIDE"
    assert client.post(seance.question(2, "demarrer"), headers=headers_a).status_code == 409

    assert client.post(seance.question(1, "clore"), headers=headers_a).status_code == 200
    close = client.post(seance.question(1, "demarrer"), headers=headers_a)
    assert close.status_code == 409
    assert close.json()["erreur"] == "SESSION_ETAT_INVALIDE"
    assert client.post(seance.question(1, "clore"), headers=headers_a).status_code == 409
    hors_ordre = client.post(seance.question(3, "demarrer"), headers=headers_a)
    assert hors_ordre.status_code == 409
    assert "question 2" in hors_ordre.json()["message"]


def test_rp10_question_avant_le_demarrage_de_la_session(
    client: TestClient, headers_a: dict[str, str], seance: Seance, db: sqlite3.Connection
) -> None:
    db.execute("UPDATE quiz_sessions SET state = 'SALLE_ATTENTE' WHERE id = ?", (seance.id,))

    response = client.post(seance.question(1, "demarrer"), headers=headers_a)

    assert response.status_code == 409
    assert response.json()["erreur"] == "SESSION_ETAT_INVALIDE"


@pytest.mark.parametrize("action", ["demarrer", "clore"])
def test_rp11_droits(
    client: TestClient,
    headers_a: dict[str, str],
    headers_b: dict[str, str],
    seance: Seance,
    action: str,
) -> None:
    path = seance.question(1, action)

    other = client.post(path, headers=headers_b)
    assert other.status_code == 403
    assert other.json()["erreur"] == "ACCES_REFUSE"
    anonymous = client.post(path)
    assert anonymous.status_code == 401
    assert anonymous.json()["erreur"] == "NON_AUTHENTIFIE"
    unknown_session = client.post(
        f"/api/sessions/9999/questions/{seance.questions[0]}/{action}", headers=headers_a
    )
    assert unknown_session.status_code == 404
    assert unknown_session.json()["erreur"] == "SESSION_INTROUVABLE"
    unknown_question = client.post(seance.url(f"/questions/9999/{action}"), headers=headers_a)
    assert unknown_question.status_code == 404
    assert unknown_question.json()["erreur"] == "QUESTION_INTROUVABLE"
    etat = client.get(seance.url(), headers=headers_a).json()
    assert etat["questionCourante"] is None


def test_rp11_droits_websocket(
    client: TestClient, headers_b: dict[str, str], seance: Seance
) -> None:
    refus = {
        (seance.url("/ws"), "b"): 4403,
        (seance.url("/ws"), ""): 4401,
        (seance.url("/ws?jeton=inconnu"), ""): 4403,
        ("/api/sessions/9999/ws", "b"): 4404,
    }
    for (path, qui), code in refus.items():
        with pytest.raises(WebSocketDisconnect) as closed:
            with client.websocket_connect(path, headers=headers_b if qui else {}):
                pass
        assert closed.value.code == code, path


# --- RP12 / RP13 : reconnexion et latence ---------------------------------------------------


def test_rp12_reconnexion(
    client: TestClient,
    headers_a: dict[str, str],
    db: sqlite3.Connection,
    seance: Seance,
) -> None:
    client.post(seance.question(1, "demarrer"), headers=headers_a)
    reculer_chrono(db, seance, 5)
    jeton = seance.etudiants["Alice"].jeton

    with client.websocket_connect(seance.url(f"/ws?jeton={jeton}")) as ws:
        debut = attendre(ws, "question:debut")

    assert debut["idQuestion"] == seance.questions[0]
    assert 14 < debut["tempsRestant"] <= 15


def test_rp13_latence_accuse_reception(
    client: TestClient,
    headers_a: dict[str, str],
    seance: Seance,
    connexions: dict[str, WebSocketTestSession],
) -> None:
    client.post(seance.question(1, "demarrer"), headers=headers_a)
    attendre(connexions["Alice"], "question:debut")

    started = time.perf_counter()
    repondre(connexions["Alice"], seance.questions[0], ["a"])
    attendre(connexions["Alice"], "reponse:accuseReception")

    assert time.perf_counter() - started < 1


# --- RP14 : fin de session ------------------------------------------------------------------


def test_rp14_fin_de_session(
    client: TestClient,
    headers_a: dict[str, str],
    seance: Seance,
    connexions: dict[str, WebSocketTestSession],
) -> None:
    for ordre in (1, 2, 3):
        client.post(seance.question(ordre, "demarrer"), headers=headers_a)
        if ordre == 1:
            repondre(connexions["Alice"], seance.questions[0], ["a"])
            attendre(connexions["Alice"], "reponse:accuseReception")
        client.post(seance.question(ordre, "clore"), headers=headers_a)

    final = client.post(seance.url("/question-suivante"), headers=headers_a)

    assert final.status_code == 200, final.text
    assert final.json()["etat"] == "TERMINEE"
    for ws in connexions.values():
        podium = attendre(ws, "session:fin")["classement"]
        assert [(ligne["rang"], ligne["pseudo"]) for ligne in podium] == [(1, "Alice"), (2, "Bob")]


def test_question_suivante_pilote_aussi_les_questions(
    client: TestClient,
    headers_a: dict[str, str],
    seance: Seance,
    connexions: dict[str, WebSocketTestSession],
) -> None:
    client.post(seance.url("/question-suivante"), headers=headers_a)
    assert attendre(connexions["Bob"], "question:debut")["idQuestion"] == seance.questions[0]

    client.post(seance.url("/question-suivante"), headers=headers_a)

    assert attendre(connexions["prof"], "question:fin")["idQuestion"] == seance.questions[0]
    assert attendre(connexions["prof"], "question:debut")["idQuestion"] == seance.questions[1]


# --- Réponses mal formées (règle de validation des choix) -----------------------------------


@pytest.mark.parametrize("choix", [[], ["z"], ["a", "b"], ["a", "a"]])
def test_choix_invalide_refuse_sans_compter(
    client: TestClient,
    headers_a: dict[str, str],
    db: sqlite3.Connection,
    seance: Seance,
    connexions: dict[str, WebSocketTestSession],
    choix: list[str],
) -> None:
    client.post(seance.question(1, "demarrer"), headers=headers_a)

    repondre(connexions["Alice"], seance.questions[0], choix)

    assert attendre(connexions["Alice"], "reponse:refusee")["erreur"] == "CHOIX_INVALIDE"
    assert points_de(db, seance.etudiants["Alice"]) == []


def test_reponse_mal_formee(
    client: TestClient,
    headers_a: dict[str, str],
    seance: Seance,
    connexions: dict[str, WebSocketTestSession],
) -> None:
    client.post(seance.question(1, "demarrer"), headers=headers_a)

    connexions["Alice"].send_json({"type": "reponse:envoyer", "donnees": {"choix": "a"}})

    assert attendre(connexions["Alice"], "reponse:refusee")["erreur"] == "VALIDATION"


def test_choix_valides_qcm_simple_et_multiple() -> None:
    assert choix_valides(QCM_SIMPLE, ["a"])
    assert choix_valides(QCM_SIMPLE, ["b"])  # faux, mais compté (0 point)
    assert not choix_valides(QCM_SIMPLE, [])
    assert not choix_valides(QCM_SIMPLE, ["a", "b"])
    assert not choix_valides(QCM_SIMPLE, ["z"])
    assert choix_valides(QCM_MULTIPLE, ["a", "c"])
    assert not choix_valides(QCM_MULTIPLE, ["a", "a"])
