"""Tests QM-28 (docs/specs/QM-28.md) : clôturer la séance (CU2.10).

Jeu de données : le cours C1 (4 pages) de A, avec le quiz Q1 (2 QCM) après la page 2, lancé
depuis la présentation ; Alice et Bob ont rejoint la séance (ajoutés par ``SessionRepository``).
"""

import sqlite3
from collections.abc import Callable, Iterator
from contextlib import ExitStack
from typing import Any

import pytest
from fastapi.testclient import TestClient
from starlette.testclient import WebSocketTestSession

from app.courses.records import CourseRecord, VersionRecord
from app.sessions.repository import SessionRepository
from tests.conftest import TEACHER_A

QCM = {
    "options": [
        {"id": "a", "libelle": "SELECT", "correcte": True},
        {"id": "b", "libelle": "DELETE", "correcte": False},
    ],
    "choixMultiple": False,
}


class Seance:
    """Une séance de Q1 lancée depuis la présentation de C1."""

    def __init__(self, id_cours: int, id_session: int, code: str, questions: list[int]) -> None:
        self.id_cours = id_cours
        self.id = id_session
        self.code = code
        self.questions = questions
        self.jetons: dict[str, str] = {}

    def url(self, suffix: str = "") -> str:
        """Chemin d'une route de la séance (par son id)."""
        return f"/api/sessions/{self.id}{suffix}"


@pytest.fixture
def seance(
    client: TestClient,
    db: sqlite3.Connection,
    seed_course: Callable[..., tuple[CourseRecord, VersionRecord]],
    headers_a: dict[str, str],
) -> Seance:
    """Séance de Q1 en salle d'attente, avec Alice et Bob."""
    course, _ = seed_course(TEACHER_A, "C1", 4)
    quiz = {
        "titre": "Q1",
        "dureeDefaut": 20,
        "apresPage": 2,
        "questions": [
            {"type": "QCM", "enonce": f"Question {i} ?", "duree": 20, "configuration": QCM}
            for i in (1, 2)
        ],
    }
    created = client.post(f"/api/cours/{course.id}/quiz", headers=headers_a, json=quiz)
    assert created.status_code == 201, created.text
    presentation = f"/api/cours/{course.id}/presentation"
    assert client.get(presentation, headers=headers_a).status_code == 200
    client.put(f"{presentation}/position", headers=headers_a, json={"position": 3})
    launched = client.post(f"{presentation}/quiz/lancer", headers=headers_a)
    assert launched.status_code == 200, launched.text
    session = launched.json()["session"]
    questions = [
        int(row["id"])
        for row in db.execute(
            "SELECT id FROM questions WHERE quiz_id = ? ORDER BY position",
            (int(created.json()["idQuiz"]),),
        )
    ]
    resultat = Seance(course.id, int(session["idSession"]), str(session["code"]), questions)
    repo = SessionRepository(db)
    for pseudo in ("Alice", "Bob"):
        resultat.jetons[pseudo] = repo.add_participant(resultat.id, pseudo).jeton
    return resultat


@pytest.fixture
def en_cours(client: TestClient, headers_a: dict[str, str], seance: Seance) -> Seance:
    """La même séance, démarrée."""
    started = client.post(seance.url("/demarrer"), headers=headers_a)
    assert started.status_code == 200, started.text
    return seance


@pytest.fixture
def ecrans(
    client: TestClient, headers_a: dict[str, str], en_cours: Seance
) -> Iterator[dict[str, WebSocketTestSession]]:
    """WebSockets de l'enseignant (``prof``) et des étudiants."""
    with ExitStack() as stack:
        sockets = {
            "prof": stack.enter_context(
                client.websocket_connect(en_cours.url("/ws"), headers=headers_a)
            )
        }
        for pseudo, jeton in en_cours.jetons.items():
            sockets[pseudo] = stack.enter_context(
                client.websocket_connect(en_cours.url(f"/ws?jeton={jeton}"))
            )
        yield sockets


def cloturer(client: TestClient, code: str, headers: dict[str, str]) -> Any:
    """POST /api/sessions/{code}/cloturer."""
    return client.post(f"/api/sessions/{code}/cloturer", headers=headers)


def attendre(ws: WebSocketTestSession, type_evenement: str) -> dict[str, Any]:
    """Lit les messages jusqu'à ``type_evenement`` ; renvoie ses ``donnees``."""
    while True:
        recu = ws.receive_json()
        if recu["type"] == type_evenement:
            return dict(recu["donnees"])


def types_jusqu_a(ws: WebSocketTestSession, type_evenement: str) -> list[str]:
    """Types des messages reçus jusqu'à ``type_evenement`` inclus."""
    types = []
    while not types or types[-1] != type_evenement:
        types.append(ws.receive_json()["type"])
    return types


def verifier_erreur(reponse: Any, statut: int, code: str) -> None:
    """Statut et code d'erreur au format de l'équipe."""
    assert reponse.status_code == statut, reponse.text
    assert reponse.json()["erreur"] == code
    assert reponse.json()["message"]


def etat(db: sqlite3.Connection, seance: Seance) -> sqlite3.Row:
    """Ligne de la séance en base."""
    row: sqlite3.Row = db.execute(
        "SELECT * FROM quiz_sessions WHERE id = ?", (seance.id,)
    ).fetchone()
    return row


@pytest.fixture
def diffusions(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> list[int]:
    """Ids des séances pour lesquelles une transition est diffusée."""
    diffuseur = client.app.state.diffuseur  # type: ignore[attr-defined]
    reelle = diffuseur.publier_transition
    appels: list[int] = []

    async def espion(connexion: sqlite3.Connection, avant: Any, chemin: Any) -> None:
        appels.append(avant.id)
        await reelle(connexion, avant, chemin)

    monkeypatch.setattr(diffuseur, "publier_transition", espion)
    return appels


# --- Scénario nominal -----------------------------------------------------------------------


def test_cloture_apres_la_derniere_question(
    client: TestClient,
    headers_a: dict[str, str],
    en_cours: Seance,
    ecrans: dict[str, WebSocketTestSession],
    db: sqlite3.Connection,
) -> None:
    for id_question in en_cours.questions:
        client.post(en_cours.url(f"/questions/{id_question}/demarrer"), headers=headers_a)
        client.post(en_cours.url(f"/questions/{id_question}/clore"), headers=headers_a)

    reponse = cloturer(client, en_cours.code, headers_a)

    assert reponse.status_code == 200, reponse.text
    assert reponse.json()["etat"] == "TERMINEE"
    assert [ligne["pseudo"] for ligne in reponse.json()["classement"]] == ["Alice", "Bob"]
    row = etat(db, en_cours)
    assert row["state"] == "TERMINEE"
    assert row["ended_at"]
    for ws in ecrans.values():
        fin = attendre(ws, "session:fin")
        assert fin["codeSession"] == en_cours.code
        assert fin["statut"] == "TERMINEE"
        assert fin["clotureeA"] == row["ended_at"]
        assert "classement" in fin


def test_le_code_expire(
    client: TestClient, headers_a: dict[str, str], en_cours: Seance, db: sqlite3.Connection
) -> None:
    assert SessionRepository(db).get_active_by_code(en_cours.code) is not None

    assert cloturer(client, en_cours.code, headers_a).status_code == 200

    assert SessionRepository(db).get_active_by_code(en_cours.code) is None


def test_cloture_depuis_la_salle_d_attente(
    client: TestClient, headers_a: dict[str, str], seance: Seance, db: sqlite3.Connection
) -> None:
    reponse = cloturer(client, seance.code, headers_a)

    assert reponse.status_code == 200, reponse.text
    assert etat(db, seance)["state"] == "TERMINEE"


def test_la_presentation_revient_au_cours(
    client: TestClient, headers_a: dict[str, str], en_cours: Seance
) -> None:
    presentation = f"/api/cours/{en_cours.id_cours}/presentation"
    assert client.get(presentation, headers=headers_a).json()["etat"] == "QUIZ_EN_COURS"

    assert cloturer(client, en_cours.code, headers_a).status_code == 200

    assert client.get(presentation, headers=headers_a).json()["etat"] == "EN_PRESENTATION"
    suivant = client.post(f"{presentation}/suivant", headers=headers_a)
    assert suivant.status_code == 200, suivant.text


def test_code_en_minuscules(
    client: TestClient, headers_a: dict[str, str], en_cours: Seance
) -> None:
    assert cloturer(client, en_cours.code.lower(), headers_a).status_code == 200


def test_code_reutilise_cloture_la_seance_active(
    client: TestClient,
    headers_a: dict[str, str],
    en_cours: Seance,
    db: sqlite3.Connection,
) -> None:
    """Un code expiré peut être redonné : c'est la séance active qui est clôturée."""
    ancienne = db.execute(
        "INSERT INTO quiz_sessions (quiz_id, code, state, started_at, ended_at)"
        " SELECT quiz_id, code, 'TERMINEE', started_at, started_at FROM quiz_sessions"
        " WHERE id = ?",
        (en_cours.id,),
    ).lastrowid

    assert cloturer(client, en_cours.code, headers_a).status_code == 200

    assert etat(db, en_cours)["state"] == "TERMINEE"
    assert db.execute("SELECT id FROM quiz_sessions WHERE id = ?", (ancienne,)).fetchone()


# --- Scénarios alternatifs --------------------------------------------------------------------


def test_a1_question_ouverte_verrouillee_avant_la_cloture(
    client: TestClient,
    headers_a: dict[str, str],
    en_cours: Seance,
    ecrans: dict[str, WebSocketTestSession],
    db: sqlite3.Connection,
) -> None:
    client.post(en_cours.url(f"/questions/{en_cours.questions[0]}/demarrer"), headers=headers_a)
    attendre(ecrans["prof"], "question:debut")

    assert cloturer(client, en_cours.code, headers_a).status_code == 200

    types = types_jusqu_a(ecrans["prof"], "session:fin")
    assert "question:fin" in types
    assert types.index("question:fin") < types.index("session:fin")
    row = etat(db, en_cours)
    assert row["question_ouverte_le"] is None
    assert row["derniere_question_fermee"] == 1


def test_plus_aucune_reponse_apres_la_cloture(
    client: TestClient,
    headers_a: dict[str, str],
    en_cours: Seance,
    ecrans: dict[str, WebSocketTestSession],
    db: sqlite3.Connection,
) -> None:
    client.post(en_cours.url(f"/questions/{en_cours.questions[0]}/demarrer"), headers=headers_a)
    attendre(ecrans["Alice"], "question:debut")
    assert cloturer(client, en_cours.code, headers_a).status_code == 200
    attendre(ecrans["Alice"], "session:fin")

    donnees = {"idQuestion": en_cours.questions[0], "choix": ["a"]}
    ecrans["Alice"].send_json({"type": "reponse:envoyer", "donnees": donnees})

    assert attendre(ecrans["Alice"], "reponse:refusee")
    assert db.execute("SELECT COUNT(*) FROM reponses").fetchone()[0] == 0


def test_a2_seance_deja_cloturee_409_sans_diffusion(
    client: TestClient,
    headers_a: dict[str, str],
    en_cours: Seance,
    diffusions: list[int],
) -> None:
    assert cloturer(client, en_cours.code, headers_a).status_code == 200

    verifier_erreur(cloturer(client, en_cours.code, headers_a), 409, "SESSION_ETAT_INVALIDE")

    assert diffusions == [en_cours.id]


def test_409_seance_annulee(
    client: TestClient, headers_a: dict[str, str], seance: Seance, diffusions: list[int]
) -> None:
    assert client.post(seance.url("/annuler"), headers=headers_a).status_code == 200

    verifier_erreur(cloturer(client, seance.code, headers_a), 409, "SESSION_ETAT_INVALIDE")
    assert not diffusions


# --- Droits et erreurs --------------------------------------------------------------------------


def test_401_sans_session(client: TestClient, en_cours: Seance, db: sqlite3.Connection) -> None:
    verifier_erreur(cloturer(client, en_cours.code, {}), 401, "NON_AUTHENTIFIE")
    assert etat(db, en_cours)["state"] == "EN_COURS"


def test_403_autre_enseignant(
    client: TestClient, headers_b: dict[str, str], en_cours: Seance, db: sqlite3.Connection
) -> None:
    verifier_erreur(cloturer(client, en_cours.code, headers_b), 403, "ACCES_REFUSE")
    assert etat(db, en_cours)["state"] == "EN_COURS"


def test_404_code_inconnu(client: TestClient, headers_a: dict[str, str]) -> None:
    verifier_erreur(cloturer(client, "ZZZZZZ", headers_a), 404, "SESSION_INTROUVABLE")


def test_503_base_indisponible(
    client: TestClient,
    headers_a: dict[str, str],
    en_cours: Seance,
    db: sqlite3.Connection,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def panne(*_args: Any, **_kwargs: Any) -> None:
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(SessionRepository, "end_session", panne)

    verifier_erreur(cloturer(client, en_cours.code, headers_a), 503, "BDD_INDISPONIBLE")
    assert etat(db, en_cours)["state"] == "EN_COURS"
