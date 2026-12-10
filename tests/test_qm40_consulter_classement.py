"""Tests de recette QM-40 (docs/specs/QM-40.md) : consulter le classement (CU3.4).

CU2.2/CU2.3/CU2.4 (lancer un quiz, rejoindre, répondre, piloter une question) n'ont pas encore
leur propre story : les fixtures ci-dessous appellent directement ``SessionRepository`` pour
poser l'état (participants, réponses, question fermée), exactement comme ``seed_next_version``
le fait pour les versions de cours. Seule la route de lecture (``GET
/api/sessions/{id}/classement``) relève de QM-40.

Jeu de données de la recette : quiz Q1 (3 questions) avec 11 participants, dont deux à égalité,
et un navigateur qui n'a pas rejoint la session.
"""

from collections.abc import Callable
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.courses.records import CourseRecord, VersionRecord
from app.sessions.repository import SessionRepository
from tests.conftest import TEACHER_A

SeedQuiz = Callable[..., int]
SeedCourse = Callable[..., tuple[CourseRecord, VersionRecord]]


def entete(jeton: str) -> dict[str, str]:
    """En-tête d'authentification participant (QM-40 : un jeton opaque, pas un JWT)."""
    return {"Authorization": f"Bearer {jeton}"}


def classement(client: TestClient, id_session: int, jeton: str | None) -> Any:
    """Envoie GET /api/sessions/{id}/classement."""
    return client.get(
        f"/api/sessions/{id_session}/classement",
        headers=entete(jeton) if jeton is not None else {},
    )


def verifier_erreur(reponse: Any, statut: int, code: str) -> None:
    """Statut et code d'erreur au format de l'équipe."""
    assert reponse.status_code == statut, reponse.text
    assert reponse.json()["erreur"] == code
    assert reponse.json()["message"]


@pytest.fixture
def q1(seed_course: SeedCourse, seed_uninserted_quiz: SeedQuiz) -> dict[str, Any]:
    """Quiz Q1, 3 questions (sans insertion : hors périmètre de QM-40)."""
    course, _ = seed_course(TEACHER_A, "Cours", 5)
    quiz_id = seed_uninserted_quiz(course_id=course.id, title="Q1", num_questions=3)
    return {"quiz_id": quiz_id}


@pytest.fixture
def session_en_cours(db: Any, q1: dict[str, Any]) -> dict[str, Any]:
    """Session sur Q1, Q1 (première question) fermée, 11 participants, dont une égalité.

    Scores après la fermeture de la question 1 : p1=3, p2=p3=2 (égalité), p4..p9=1 (6 ex æquo),
    p10=p11=0 (égalité, p11 hors du top 10).
    """
    repo = SessionRepository(db)
    session = repo.create_session(q1["quiz_id"])
    questions = _questions(db, q1["quiz_id"])
    q_pos1 = questions[0]

    participants = {}
    scores = [3, 2, 2, 1, 1, 1, 1, 1, 1, 0, 0]
    for index, score in enumerate(scores, start=1):
        pseudo = f"Etudiant{index}"
        participant = repo.add_participant(session.id, pseudo)
        participants[pseudo] = participant
        # Une seule réponse à la question 1, valant directement ``score`` points (CU1.8, le
        # barème, n'existe pas encore : un point par bonne réponse n'aurait pas suffi à modéliser
        # des scores > 1 avec une seule question fermée, donc on force les points ici).
        repo.enregistrer_reponse(participant.id, q_pos1, est_correcte=score > 0, points=score)
    repo.close_question(session.id, 1)

    return {
        "id_session": session.id,
        "quiz_id": q1["quiz_id"],
        "questions": questions,
        "participants": participants,
    }


def _questions(db: Any, quiz_id: int) -> list[int]:
    rows = db.execute(
        "SELECT id FROM questions WHERE quiz_id = ? ORDER BY position", (quiz_id,)
    ).fetchall()
    return [int(row["id"]) for row in rows]


# --- RC-01 : consulter le classement --------------------------------------------------------


def test_rc01_consulter_classement(
    client: TestClient, session_en_cours: dict[str, Any]
) -> None:
    moi = session_en_cours["participants"]["Etudiant1"]

    reponse = classement(client, session_en_cours["id_session"], moi.jeton)

    assert reponse.status_code == 200, reponse.text
    corps = reponse.json()
    assert corps["enAttente"] is False
    assert len(corps["top10"]) == 10
    assert corps["maLigne"] == {"rang": 1, "pseudo": "Etudiant1", "score": 3, "estMoi": True}


# --- RC-02 : aucune question close ----------------------------------------------------------


def test_rc02_aucune_question_fermee(client: TestClient, db: Any, q1: dict[str, Any]) -> None:
    repo = SessionRepository(db)
    session = repo.create_session(q1["quiz_id"])
    participant = repo.add_participant(session.id, "Etudiant1")

    reponse = classement(client, session.id, participant.jeton)

    assert reponse.status_code == 200, reponse.text
    corps = reponse.json()
    assert corps["enAttente"] is True
    assert corps["top10"] == []
    assert corps["maLigne"] is None


# --- RC-03 : hors du top 10 -----------------------------------------------------------------


def test_rc03_hors_du_top10(client: TestClient, session_en_cours: dict[str, Any]) -> None:
    onzieme = session_en_cours["participants"]["Etudiant11"]

    reponse = classement(client, session_en_cours["id_session"], onzieme.jeton)

    corps = reponse.json()
    assert len(corps["top10"]) == 10
    assert all(not ligne["estMoi"] for ligne in corps["top10"])
    assert corps["maLigne"] == {"rang": 10, "pseudo": "Etudiant11", "score": 0, "estMoi": True}


# --- RC-04 : égalité = même rang -------------------------------------------------------------


def test_rc04_egalite_meme_rang(client: TestClient, session_en_cours: dict[str, Any]) -> None:
    moi = session_en_cours["participants"]["Etudiant2"]  # à égalité avec Etudiant3 (score 2)

    corps = classement(client, session_en_cours["id_session"], moi.jeton).json()

    rangs = {ligne["pseudo"]: ligne["rang"] for ligne in corps["top10"]}
    assert rangs["Etudiant2"] == rangs["Etudiant3"] == 2
    # Etudiant10 (top10) et Etudiant11 (hors top10) sont aussi à égalité, même rang.
    dixieme = session_en_cours["participants"]["Etudiant10"]
    corps_dixieme = classement(client, session_en_cours["id_session"], dixieme.jeton).json()
    assert corps_dixieme["maLigne"]["rang"] == 10


# --- RC-05 : mise à jour après chaque question ------------------------------------------------


def test_rc05_mise_a_jour_apres_question_suivante(
    client: TestClient, db: Any, session_en_cours: dict[str, Any]
) -> None:
    repo = SessionRepository(db)
    moi = session_en_cours["participants"]["Etudiant1"]
    avant = classement(client, session_en_cours["id_session"], moi.jeton).json()

    q_pos2 = session_en_cours["questions"][1]
    repo.enregistrer_reponse(moi.id, q_pos2, est_correcte=True, points=1)
    repo.close_question(session_en_cours["id_session"], 2)

    apres = classement(client, session_en_cours["id_session"], moi.jeton).json()
    assert apres["maLigne"]["score"] == avant["maLigne"]["score"] + 1


# --- RC-06 / RC-07 : podium puis classement final conservé -----------------------------------


def test_rc06_rc07_classement_final_reste_visible(
    client: TestClient, db: Any, session_en_cours: dict[str, Any]
) -> None:
    repo = SessionRepository(db)
    repo.end_session(session_en_cours["id_session"])
    moi = session_en_cours["participants"]["Etudiant1"]

    reponse = classement(client, session_en_cours["id_session"], moi.jeton)

    assert reponse.status_code == 200, reponse.text
    corps = reponse.json()
    assert corps["etatSession"] == "TERMINEE"
    assert len(corps["top10"]) == 10  # toujours visible après la fin (RC-07)


# --- RC-08 : classement cumulé — hors périmètre (cahier §3, non tranché avec le client) -------
# Aucun endpoint ni champ « cumulé » n'est exposé ; rien à tester côté back tant que ce n'est
# pas validé. Voir docs/specs/QM-40.md.


# --- RC-09 : coupure réseau --------------------------------------------------------------------
# Satisfait trivialement : GET sans état ni effet de bord, un simple nouvel appel du front après
# reconnexion renvoie l'état courant. Rien à tester de spécifique côté back.


# --- RC-10 : droits --------------------------------------------------------------------------


def test_rc10_jeton_invalide(client: TestClient, session_en_cours: dict[str, Any]) -> None:
    reponse = classement(client, session_en_cours["id_session"], "jeton-inexistant")
    verifier_erreur(reponse, 401, "NON_AUTHENTIFIE")


def test_rc10_sans_jeton(client: TestClient, session_en_cours: dict[str, Any]) -> None:
    reponse = classement(client, session_en_cours["id_session"], None)
    verifier_erreur(reponse, 401, "NON_AUTHENTIFIE")


def test_rc10_session_inconnue(client: TestClient, session_en_cours: dict[str, Any]) -> None:
    moi = session_en_cours["participants"]["Etudiant1"]
    reponse = classement(client, 999999, moi.jeton)
    verifier_erreur(reponse, 404, "SESSION_INTROUVABLE")


def test_rc10_non_participant_d_une_autre_session(
    client: TestClient,
    db: Any,
    seed_course: SeedCourse,
    seed_uninserted_quiz: SeedQuiz,
    session_en_cours: dict[str, Any],
) -> None:
    """Un jeton valide, mais pour une autre session (le navigateur qui n'a pas rejoint
    celle-ci) : refusé, pas confondu avec « jeton invalide ». L'autre session porte sur un
    autre quiz : QM-15 n'autorise qu'une session active par quiz."""
    course, _ = seed_course(TEACHER_A, "Autre cours", 5)
    autre_quiz = seed_uninserted_quiz(course_id=course.id, title="Q2", num_questions=1)
    repo = SessionRepository(db)
    autre_session = repo.create_session(autre_quiz)
    intrus = repo.add_participant(autre_session.id, "Intrus")

    reponse = classement(client, session_en_cours["id_session"], intrus.jeton)

    verifier_erreur(reponse, 403, "ACCES_REFUSE")
