"""QM-21 acceptance tests: consult a closed question's results (teacher side).

A session is launched from the course presentation (QM-15) with a single question, so that
"démarrer" plus one "question-suivante" open it, and a second "question-suivante" closes it
and ends the session in the same step
(RR-06 reload and RR-07 history read the exact same, already-closed, state).

Joining and answering (CU2.3 / CU2.4) have no HTTP route yet: participants and answers are
seeded through ``SessionRepository``, as in QM-15's own tests.
"""

import sqlite3
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.sessions.repository import SessionRepository
from app.sessions.service import SessionService

QCM_TROIS_OPTIONS = {
    "options": [
        {"id": "a", "libelle": "SELECT", "correcte": True},
        {"id": "b", "libelle": "DELETE", "correcte": False},
        {"id": "c", "libelle": "DROP", "correcte": False},
    ],
    "choixMultiple": False,
}

RELIER_TROIS_PAIRES = {
    "paires": [
        {"gauche": "INSERT", "droite": "Ajouter"},
        {"gauche": "UPDATE", "droite": "Modifier"},
        {"gauche": "DELETE", "droite": "Supprimer"},
    ]
}

LIBRE_ACCEPTE_O_N = {
    "reponsesAcceptees": ["o(n)"],
    "sensibleCasse": False,
    "note": True,
}


def resultats_url(session_id: int, question_id: int) -> str:
    """Results endpoint path."""
    return f"/api/sessions/{session_id}/questions/{question_id}/resultats"


def setup_quiz_session(
    client: TestClient, headers: dict[str, str], course_id: int, question: dict[str, Any]
) -> dict[str, Any]:
    """Create a 1-question quiz after page 2, launch its session, return ids."""
    payload = {"titre": "Quiz", "dureeDefaut": 20, "apresPage": 2, "questions": [question]}
    created = client.post(f"/api/cours/{course_id}/quiz", headers=headers, json=payload)
    assert created.status_code == 201, created.text
    quiz_id = created.json()["idQuiz"]
    question_id = created.json()["questions"][0]["idQuestion"]

    client.get(f"/api/cours/{course_id}/presentation", headers=headers)
    client.put(
        f"/api/cours/{course_id}/presentation/position", headers=headers, json={"position": 3}
    )
    launched = client.post(f"/api/cours/{course_id}/presentation/quiz/lancer", headers=headers)
    assert launched.status_code == 200, launched.text
    session_id = launched.json()["session"]["idSession"]
    return {"quiz_id": quiz_id, "question_id": question_id, "session_id": session_id}


def join(db: sqlite3.Connection, session_id: int, nb_participants: int) -> list[int]:
    """Add ``nb_participants`` students and return their participant ids."""
    repo = SessionRepository(db)
    return [repo.add_participant(session_id, f"etu{i}").id for i in range(nb_participants)]


def start_and_close(client: TestClient, headers: dict[str, str], session_id: int) -> None:
    """Start the session then open question 1 (since QM-7, ``demarrer`` opens no question)."""
    started = client.post(f"/api/sessions/{session_id}/demarrer", headers=headers)
    assert started.status_code == 200, started.text
    opened = client.post(f"/api/sessions/{session_id}/question-suivante", headers=headers)
    assert opened.status_code == 200, opened.text


def close(client: TestClient, headers: dict[str, str], session_id: int) -> None:
    """Advance past the only question: closes it and ends the session."""
    response = client.post(f"/api/sessions/{session_id}/question-suivante", headers=headers)
    assert response.status_code == 200, response.text


def get_resultats(client: TestClient, headers: dict[str, str], setup: dict[str, Any]) -> Any:
    """GET the results of ``setup``'s question."""
    return client.get(resultats_url(setup["session_id"], setup["question_id"]), headers=headers)


# --- RR-01 / RR-02: histogramme et pourcentages (QCM) -------------------------------------


def test_rr01_resultats_en_direct_qcm(
    client: TestClient, headers_a: dict[str, str], seed_course: Any, db: sqlite3.Connection
) -> None:
    course, _ = seed_course(pages=5)
    setup = setup_quiz_session(
        client, headers_a, course.id, {"type": "QCM", "enonce": "?", "duree": 20,
                                       "configuration": QCM_TROIS_OPTIONS}
    )
    participants = join(db, setup["session_id"], 4)
    start_and_close(client, headers_a, setup["session_id"])
    repo = SessionRepository(db)
    repo.enregistrer_reponse(participants[0], setup["question_id"], True, 1000, contenu=["a"])
    repo.enregistrer_reponse(participants[1], setup["question_id"], False, 0, contenu=["b"])
    repo.enregistrer_reponse(participants[2], setup["question_id"], False, 0, contenu=["c"])
    close(client, headers_a, setup["session_id"])

    response = get_resultats(client, headers_a, setup)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["nbParticipants"] == 4
    assert body["nbReponses"] == 3
    options = {o["idOption"]: o for o in body["repartitionOptions"]}
    assert options["a"]["correcte"] is True
    assert options["b"]["correcte"] is False


def test_rr02_pourcentages_calcules_sur_les_reponses_recues(
    client: TestClient, headers_a: dict[str, str], seed_course: Any, db: sqlite3.Connection
) -> None:
    course, _ = seed_course(pages=5)
    setup = setup_quiz_session(
        client, headers_a, course.id, {"type": "QCM", "enonce": "?", "duree": 20,
                                       "configuration": QCM_TROIS_OPTIONS}
    )
    participants = join(db, setup["session_id"], 25)
    start_and_close(client, headers_a, setup["session_id"])
    repo = SessionRepository(db)
    distribution = ["a"] * 17 + ["b"] * 6 + ["c"] * 2
    for participant_id, choix in zip(participants, distribution, strict=True):
        repo.enregistrer_reponse(
            participant_id, setup["question_id"], choix == "a", 0, contenu=[choix]
        )
    close(client, headers_a, setup["session_id"])

    body = get_resultats(client, headers_a, setup).json()
    pourcentages = {o["idOption"]: o["pourcentage"] for o in body["repartitionOptions"]}
    assert pourcentages == {"a": 68, "b": 24, "c": 8}


# --- RR-03 / RR-04: taux de réussite, temps moyen, aucune réponse -------------------------


def test_rr03_taux_de_reussite_et_temps_moyen(
    client: TestClient, headers_a: dict[str, str], seed_course: Any, db: sqlite3.Connection
) -> None:
    course, _ = seed_course(pages=5)
    setup = setup_quiz_session(
        client, headers_a, course.id, {"type": "QCM", "enonce": "?", "duree": 20,
                                       "configuration": QCM_TROIS_OPTIONS}
    )
    participants = join(db, setup["session_id"], 28)
    start_and_close(client, headers_a, setup["session_id"])
    repo = SessionRepository(db)
    for index in range(17):
        repo.enregistrer_reponse(
            participants[index], setup["question_id"], True, 1000,
            contenu=["a"], secondes_ecoulees=10.0,
        )
    close(client, headers_a, setup["session_id"])

    body = get_resultats(client, headers_a, setup).json()
    assert body["tauxReussite"] == 61
    assert body["tempsMoyen"] == 10.0


def test_rr04_aucune_reponse(
    client: TestClient, headers_a: dict[str, str], seed_course: Any, db: sqlite3.Connection
) -> None:
    course, _ = seed_course(pages=5)
    setup = setup_quiz_session(
        client, headers_a, course.id, {"type": "QCM", "enonce": "?", "duree": 20,
                                       "configuration": QCM_TROIS_OPTIONS}
    )
    join(db, setup["session_id"], 3)
    start_and_close(client, headers_a, setup["session_id"])
    close(client, headers_a, setup["session_id"])

    body = get_resultats(client, headers_a, setup).json()
    assert body["nbReponses"] == 0
    assert body["tauxReussite"] == 0
    assert body["tempsMoyen"] is None
    assert all(o["nombre"] == 0 and o["pourcentage"] == 0 for o in body["repartitionOptions"])


# --- RR-05 / RR-06 / RR-07: clôture, rechargement, historique -----------------------------


def test_rr05_avant_la_cloture(
    client: TestClient, headers_a: dict[str, str], seed_course: Any, db: sqlite3.Connection
) -> None:
    course, _ = seed_course(pages=5)
    setup = setup_quiz_session(
        client, headers_a, course.id, {"type": "QCM", "enonce": "?", "duree": 20,
                                       "configuration": QCM_TROIS_OPTIONS}
    )
    join(db, setup["session_id"], 1)
    start_and_close(client, headers_a, setup["session_id"])

    response = get_resultats(client, headers_a, setup)
    assert response.status_code == 409
    assert response.json()["erreur"] == "QUESTION_NON_CLOSE"


def test_rr06_et_rr07_meme_resultat_apres_rechargement_et_apres_la_seance(
    client: TestClient, headers_a: dict[str, str], seed_course: Any, db: sqlite3.Connection
) -> None:
    course, _ = seed_course(pages=5)
    setup = setup_quiz_session(
        client, headers_a, course.id, {"type": "QCM", "enonce": "?", "duree": 20,
                                       "configuration": QCM_TROIS_OPTIONS}
    )
    participants = join(db, setup["session_id"], 2)
    start_and_close(client, headers_a, setup["session_id"])
    SessionRepository(db).enregistrer_reponse(
        participants[0], setup["question_id"], True, 1000, contenu=["a"]
    )
    close(client, headers_a, setup["session_id"])

    first = get_resultats(client, headers_a, setup).json()
    second = get_resultats(client, headers_a, setup).json()
    assert first == second  # RR-06: reload shows the same thing
    # RR-07: the session is now TERMINEE (single-question quiz) — same endpoint, same data.
    state = client.get(f"/api/sessions/{setup['session_id']}", headers=headers_a).json()
    assert state["etat"] == "TERMINEE"


# --- RR-08: points à relier ----------------------------------------------------------------


def test_rr08_points_a_relier(
    client: TestClient, headers_a: dict[str, str], seed_course: Any, db: sqlite3.Connection
) -> None:
    course, _ = seed_course(pages=5)
    setup = setup_quiz_session(
        client, headers_a, course.id, {"type": "RELIER", "enonce": "?", "duree": 20,
                                       "configuration": RELIER_TROIS_PAIRES}
    )
    participants = join(db, setup["session_id"], 2)
    start_and_close(client, headers_a, setup["session_id"])
    repo = SessionRepository(db)
    repo.enregistrer_reponse(
        participants[0], setup["question_id"], True, 1000,
        contenu={"INSERT": "Ajouter", "UPDATE": "Modifier", "DELETE": "Supprimer"},
    )
    repo.enregistrer_reponse(
        participants[1], setup["question_id"], False, 0,
        contenu={"INSERT": "Ajouter", "UPDATE": "Mauvaise", "DELETE": "Supprimer"},
    )
    close(client, headers_a, setup["session_id"])

    body = get_resultats(client, headers_a, setup).json()
    paires = {p["gauche"]: p["pourcentage"] for p in body["repartitionPaires"]}
    assert paires == {"INSERT": 100, "UPDATE": 50, "DELETE": 100}


# --- RR-09: réponse libre --------------------------------------------------------------------


def test_rr09_reponse_libre_regroupe_sans_tenir_compte_de_la_casse(
    client: TestClient, headers_a: dict[str, str], seed_course: Any, db: sqlite3.Connection
) -> None:
    course, _ = seed_course(pages=5)
    setup = setup_quiz_session(
        client, headers_a, course.id, {"type": "LIBRE", "enonce": "?", "duree": 20,
                                       "configuration": LIBRE_ACCEPTE_O_N}
    )
    reponses_libres = ["O(n)", "o(n)"] + [f"faux{i}" for i in range(10)]
    participants = join(db, setup["session_id"], len(reponses_libres))
    start_and_close(client, headers_a, setup["session_id"])
    repo = SessionRepository(db)
    for participant_id, texte in zip(participants, reponses_libres, strict=True):
        repo.enregistrer_reponse(
            participant_id, setup["question_id"], texte in ("O(n)", "o(n)"), 0, contenu=texte
        )
    close(client, headers_a, setup["session_id"])

    body = get_resultats(client, headers_a, setup).json()
    groupe_o_n = next(l for l in body["repartitionLibre"] if l["reponse"].lower() == "o(n)")
    assert groupe_o_n["nombre"] == 2
    assert groupe_o_n["correcte"] is True
    autres = next(l for l in body["repartitionLibre"] if l["reponse"] == "Autres")
    assert autres["nombre"] == 1  # 11 groupes distincts, 10 lignes affichées, 1 dans "Autres"


# --- RR-10: quiz Sondage ---------------------------------------------------------------------


def test_rr10_quiz_sondage_pas_de_taux_ni_de_bonne_reponse(
    client: TestClient, headers_a: dict[str, str], seed_course: Any, db: sqlite3.Connection
) -> None:
    course, _ = seed_course(pages=5)
    setup = setup_quiz_session(
        client, headers_a, course.id, {"type": "QCM", "enonce": "?", "duree": 20,
                                       "configuration": QCM_TROIS_OPTIONS}
    )
    db.execute("UPDATE quizzes SET mode = 'SONDAGE' WHERE id = ?", (setup["quiz_id"],))
    participants = join(db, setup["session_id"], 2)
    start_and_close(client, headers_a, setup["session_id"])
    SessionRepository(db).enregistrer_reponse(
        participants[0], setup["question_id"], False, 0, contenu=["a"]
    )
    close(client, headers_a, setup["session_id"])

    body = get_resultats(client, headers_a, setup).json()
    assert body["tauxReussite"] is None
    assert body["tempsMoyen"] is None
    assert all(o["correcte"] is None for o in body["repartitionOptions"])
    assert body["repartitionOptions"][0]["nombre"] == 1  # répartition seule : conservée


# --- RR-11: anonymat ---------------------------------------------------------------------


def test_rr11_aucun_pseudo_dans_la_reponse(
    client: TestClient, headers_a: dict[str, str], seed_course: Any, db: sqlite3.Connection
) -> None:
    course, _ = seed_course(pages=5)
    setup = setup_quiz_session(
        client, headers_a, course.id, {"type": "QCM", "enonce": "?", "duree": 20,
                                       "configuration": QCM_TROIS_OPTIONS}
    )
    participants = join(db, setup["session_id"], 1)
    start_and_close(client, headers_a, setup["session_id"])
    SessionRepository(db).enregistrer_reponse(
        participants[0], setup["question_id"], True, 1000, contenu=["a"]
    )
    close(client, headers_a, setup["session_id"])

    response = get_resultats(client, headers_a, setup)
    assert "pseudo" not in response.text.lower()
    assert "etu0" not in response.text


# --- RR-13: droits -------------------------------------------------------------------------


def test_rr13_autre_enseignant(
    client: TestClient,
    headers_a: dict[str, str],
    headers_b: dict[str, str],
    seed_course: Any,
    db: sqlite3.Connection,
) -> None:
    course, _ = seed_course(pages=5)
    setup = setup_quiz_session(
        client, headers_a, course.id, {"type": "QCM", "enonce": "?", "duree": 20,
                                       "configuration": QCM_TROIS_OPTIONS}
    )
    join(db, setup["session_id"], 1)
    start_and_close(client, headers_a, setup["session_id"])
    close(client, headers_a, setup["session_id"])

    response = get_resultats(client, headers_b, setup)
    assert response.status_code == 403
    assert response.json()["erreur"] == "ACCES_REFUSE"


def test_rr13_sans_jeton(client: TestClient) -> None:
    assert client.get(resultats_url(9999, 9999)).status_code == 401


def test_rr13_session_inconnue(client: TestClient, headers_a: dict[str, str]) -> None:
    response = client.get(resultats_url(9999, 9999), headers=headers_a)
    assert response.status_code == 404
    assert response.json()["erreur"] == "SESSION_INTROUVABLE"


def test_rr13_question_inconnue(
    client: TestClient, headers_a: dict[str, str], seed_course: Any
) -> None:
    course, _ = seed_course(pages=5)
    setup = setup_quiz_session(
        client, headers_a, course.id, {"type": "QCM", "enonce": "?", "duree": 20,
                                       "configuration": QCM_TROIS_OPTIONS}
    )
    response = client.get(resultats_url(setup["session_id"], 9999), headers=headers_a)
    assert response.status_code == 404
    assert response.json()["erreur"] == "QUESTION_INTROUVABLE"


# --- RR-14: base indisponible ---------------------------------------------------------------


def test_rr14_base_indisponible(
    client: TestClient,
    headers_a: dict[str, str],
    seed_course: Any,
    db: sqlite3.Connection,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    course, _ = seed_course(pages=5)
    setup = setup_quiz_session(
        client, headers_a, course.id, {"type": "QCM", "enonce": "?", "duree": 20,
                                       "configuration": QCM_TROIS_OPTIONS}
    )
    join(db, setup["session_id"], 1)
    start_and_close(client, headers_a, setup["session_id"])
    close(client, headers_a, setup["session_id"])

    def fail_db(*_args: Any, **_kwargs: Any) -> Any:
        raise sqlite3.OperationalError("connection refused")

    monkeypatch.setattr(SessionRepository, "list_reponses_for_question", fail_db)
    response = get_resultats(client, headers_a, setup)
    assert response.status_code == 503
    assert response.json()["erreur"] == "BDD_INDISPONIBLE"


def test_reponse_envoyee_en_direct_visible_dans_les_resultats(
    client: TestClient, headers_a: dict[str, str], seed_course: Any, db: sqlite3.Connection
) -> None:
    """Intégration QM-7 → QM-21 : une réponse reçue en direct (``SessionService.answer``)
    est comptée dans les résultats, avec son temps de réponse mesuré par le serveur."""
    course, _ = seed_course(pages=5)
    setup = setup_quiz_session(
        client, headers_a, course.id, {"type": "QCM", "enonce": "?", "duree": 20,
                                       "configuration": QCM_TROIS_OPTIONS}
    )
    etudiant = SessionRepository(db).add_participant(setup["session_id"], "etu")
    start_and_close(client, headers_a, setup["session_id"])
    SessionService(db).answer(etudiant, setup["question_id"], ["a"])
    close(client, headers_a, setup["session_id"])

    response = get_resultats(client, headers_a, setup)

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["nbReponses"] == 1
    options = {o["idOption"]: o for o in body["repartitionOptions"]}
    assert options["a"]["nombre"] == 1
    assert body["tauxReussite"] == 100
    assert body["tempsMoyen"] is not None
