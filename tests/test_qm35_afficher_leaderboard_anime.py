"""Tests CU3.2 (docs/specs/QM-35.md) : afficher un leaderboard animé."""

import sqlite3
from collections.abc import Callable
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.courses.records import CourseRecord, VersionRecord
from app.leaderboards.animation import calculer_deltas, classer
from app.leaderboards.repository import LeaderboardRepository
from app.sessions.repository import SessionRepository
from tests.conftest import TEACHER_A

SeedCourse = Callable[..., tuple[CourseRecord, VersionRecord]]


@pytest.fixture
def jeu(
    db: sqlite3.Connection,
    seed_course: SeedCourse,
    add_leaderboard: Callable[..., dict[str, int]],
    seed_uninserted_quiz: Callable[..., int],
) -> dict[str, int]:
    """C1 de A : quiz Q1, Q2, Q3 (Q3 hors leaderboard), L1 = Q1 (coef 1) + Q2 (coef 2)."""
    c1, _ = seed_course(TEACHER_A, "C1", 10)
    ids = {nom: seed_uninserted_quiz(c1.id, nom) for nom in ("Q1", "Q2", "Q3")}
    l1 = add_leaderboard(c1.id, 8, "Classement S1")["idLeaderboard"]
    LeaderboardRepository(db).update_leaderboard(
        l1, "Classement S1", [(ids["Q1"], 1.0), (ids["Q2"], 2.0)]
    )
    return {"c1": c1.id, "l1": l1, "q1": ids["Q1"], "q2": ids["Q2"], "q3": ids["Q3"]}


def jouer(
    db: sqlite3.Connection,
    quiz_id: int,
    points: dict[str, int],
    etat: str = "TERMINEE",
    fermees: int = 1,
) -> dict[str, str]:
    """Une séance du quiz où chaque pseudo a marqué ``points`` ; renvoie les jetons."""
    sessions = SessionRepository(db)
    session = sessions.create_session(quiz_id)
    question = db.execute("SELECT id FROM questions WHERE quiz_id = ?", (quiz_id,)).fetchone()[0]
    jetons = {}
    for pseudo, valeur in points.items():
        participant = sessions.add_participant(session.id, pseudo)
        sessions.enregistrer_reponse(participant.id, question, est_correcte=True, points=valeur)
        jetons[pseudo] = participant.jeton
    db.execute(
        "UPDATE quiz_sessions SET state = ?, derniere_question_fermee = ? WHERE id = ?",
        (etat, fermees, session.id),
    )
    return jetons


def afficher(client: TestClient, id_lb: int, headers: dict[str, str]) -> Any:
    """GET /api/leaderboards/{id}/affichage."""
    return client.get(f"/api/leaderboards/{id_lb}/affichage", headers=headers)


def lignes(reponse: Any) -> list[tuple[Any, ...]]:
    """``(rang, rangPrecedent, deltaRang, pseudo, score)`` de chaque ligne."""
    assert reponse.status_code == 200, reponse.text
    return [
        (l["rang"], l["rangPrecedent"], l["deltaRang"], l["pseudo"], l["score"])
        for l in reponse.json()["lignes"]
    ]


def verifier_erreur(reponse: Any, statut: int, code: str) -> None:
    """Statut et code d'erreur au format de l'équipe."""
    assert reponse.status_code == statut, reponse.text
    assert reponse.json()["erreur"] == code
    assert reponse.json()["message"]


def bearer(jeton: str) -> dict[str, str]:
    """En-tête d'un étudiant (jeton de participant)."""
    return {"Authorization": f"Bearer {jeton}"}


# --- règles pures -----------------------------------------------------------------------------


def test_classer_egalites_au_meme_rang_et_tri_alphabetique() -> None:
    assert classer({"zoe": 50, "Bob": 80, "alice": 80, "eve": 10}) == [
        (1, "alice", 80),
        (1, "Bob", 80),
        (3, "zoe", 50),
        (4, "eve", 10),
    ]


def test_calculer_deltas() -> None:
    lignes_animees = calculer_deltas(
        [(1, "a", 30), (2, "b", 20), (3, "c", 10)], {"a": 2, "b": 1}
    )

    deltas = [(l.rang_precedent, l.delta_rang) for l in lignes_animees]
    assert deltas == [(2, 1), (1, -1), (None, None)]


def test_calculer_deltas_sans_historique() -> None:
    assert calculer_deltas([(1, "a", 30)], None)[0].rang_precedent is None


# --- GET /api/leaderboards/{id}/affichage -----------------------------------------------------


def test_a1_aucun_score_classement_vide(
    client: TestClient, jeu: dict[str, int], headers_a: dict[str, str]
) -> None:
    reponse = afficher(client, jeu["l1"], headers_a)

    assert reponse.status_code == 200, reponse.text
    assert reponse.json() == {"nom": "Classement S1", "dateMaj": None, "podium": [], "lignes": []}


def test_a2_premier_affichage_sans_rang_precedent(
    client: TestClient, jeu: dict[str, int], headers_a: dict[str, str], db: sqlite3.Connection
) -> None:
    jouer(db, jeu["q1"], {"Lou": 300, "Max": 500, "Ana": 100, "Zed": 50})

    reponse = afficher(client, jeu["l1"], headers_a)

    assert lignes(reponse) == [
        (1, None, None, "Max", 500),
        (2, None, None, "Lou", 300),
        (3, None, None, "Ana", 100),
        (4, None, None, "Zed", 50),
    ]
    corps = reponse.json()
    assert corps["podium"] == corps["lignes"][:3]
    assert corps["dateMaj"]
    assert set(corps["lignes"][0]) == {"rang", "rangPrecedent", "deltaRang", "pseudo", "score"}


def test_nominal_montees_et_descentes_apres_un_nouveau_quiz(
    client: TestClient, jeu: dict[str, int], headers_a: dict[str, str], db: sqlite3.Connection
) -> None:
    jouer(db, jeu["q1"], {"Lou": 300, "Max": 500, "Ana": 100})
    premier = afficher(client, jeu["l1"], headers_a)
    # Q2 compte double : Ana passe devant, et Kim arrive.
    jouer(db, jeu["q2"], {"Ana": 300, "Kim": 100})

    reponse = afficher(client, jeu["l1"], headers_a)

    assert lignes(reponse) == [
        (1, 3, 2, "Ana", 700),
        (2, 1, -1, "Max", 500),
        (3, 2, -1, "Lou", 300),
        (4, None, None, "Kim", 200),
    ]
    assert reponse.json()["dateMaj"] >= premier.json()["dateMaj"]


def test_meme_classement_meme_animation_pour_tous_les_ecrans(
    client: TestClient, jeu: dict[str, int], headers_a: dict[str, str], db: sqlite3.Connection
) -> None:
    jouer(db, jeu["q1"], {"Lou": 300, "Max": 500})
    afficher(client, jeu["l1"], headers_a)
    jouer(db, jeu["q2"], {"Lou": 200})
    deuxieme = afficher(client, jeu["l1"], headers_a)

    troisieme = afficher(client, jeu["l1"], headers_a)

    assert lignes(troisieme) == lignes(deuxieme) == [
        (1, 2, 1, "Lou", 700),
        (2, 1, -1, "Max", 500),
    ]
    assert troisieme.json()["dateMaj"] == deuxieme.json()["dateMaj"]


def test_a3_egalite_meme_rang_ordre_alphabetique(
    client: TestClient, jeu: dict[str, int], headers_a: dict[str, str], db: sqlite3.Connection
) -> None:
    jouer(db, jeu["q1"], {"zoe": 200, "Bob": 200, "alice": 200, "Max": 100})

    assert [(r, p) for r, _, _, p, _ in lignes(afficher(client, jeu["l1"], headers_a))] == [
        (1, "alice"),
        (1, "Bob"),
        (1, "zoe"),
        (4, "Max"),
    ]


def test_seances_comptees(
    client: TestClient, jeu: dict[str, int], headers_a: dict[str, str], db: sqlite3.Connection
) -> None:
    """Dernière séance de chaque quiz du leaderboard, ni annulée ni sans question fermée."""
    jouer(db, jeu["q1"], {"Ancien": 900})
    jouer(db, jeu["q1"], {"Lou": 100})  # la plus récente de Q1 remplace la première
    jouer(db, jeu["q1"], {"Annule": 900}, etat="ANNULEE")
    jouer(db, jeu["q2"], {"Attente": 900}, etat="EN_COURS", fermees=0)
    jouer(db, jeu["q3"], {"HorsLeaderboard": 900})

    assert lignes(afficher(client, jeu["l1"], headers_a)) == [(1, None, None, "Lou", 100)]


def test_quiz_sondage_ne_compte_pas(
    client: TestClient, jeu: dict[str, int], headers_a: dict[str, str], db: sqlite3.Connection
) -> None:
    db.execute("UPDATE quizzes SET mode = 'SONDAGE' WHERE id = ?", (jeu["q2"],))
    jouer(db, jeu["q1"], {"Lou": 100})
    jouer(db, jeu["q2"], {"Max": 900})

    assert lignes(afficher(client, jeu["l1"], headers_a)) == [(1, None, None, "Lou", 100)]


def test_etudiant_d_une_seance_du_leaderboard(
    client: TestClient, jeu: dict[str, int], db: sqlite3.Connection
) -> None:
    jetons = jouer(db, jeu["q1"], {"Lou": 100})

    reponse = afficher(client, jeu["l1"], bearer(jetons["Lou"]))

    assert lignes(reponse) == [(1, None, None, "Lou", 100)]


def test_403_etudiant_d_un_quiz_hors_leaderboard(
    client: TestClient, jeu: dict[str, int], db: sqlite3.Connection
) -> None:
    jetons = jouer(db, jeu["q3"], {"Lou": 100})

    verifier_erreur(afficher(client, jeu["l1"], bearer(jetons["Lou"])), 403, "ACCES_REFUSE")


def test_403_autre_enseignant(
    client: TestClient, jeu: dict[str, int], headers_b: dict[str, str]
) -> None:
    verifier_erreur(afficher(client, jeu["l1"], headers_b), 403, "ACCES_REFUSE")


@pytest.mark.parametrize("headers", [{}, {"Authorization": "Bearer inconnu"}])
def test_401_sans_session_ni_jeton(
    client: TestClient, jeu: dict[str, int], headers: dict[str, str]
) -> None:
    verifier_erreur(afficher(client, jeu["l1"], headers), 401, "NON_AUTHENTIFIE")


def test_404_leaderboard_introuvable(client: TestClient, headers_a: dict[str, str]) -> None:
    verifier_erreur(afficher(client, 999, headers_a), 404, "LEADERBOARD_INTROUVABLE")


def test_503_base_indisponible(
    client: TestClient,
    jeu: dict[str, int],
    headers_a: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def panne(*_args: Any, **_kwargs: Any) -> None:
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(LeaderboardRepository, "counted_sessions", panne)

    verifier_erreur(afficher(client, jeu["l1"], headers_a), 503, "BDD_INDISPONIBLE")


def test_supprimer_le_leaderboard_supprime_son_affichage(
    client: TestClient, jeu: dict[str, int], headers_a: dict[str, str], db: sqlite3.Connection
) -> None:
    jouer(db, jeu["q1"], {"Lou": 100})
    assert afficher(client, jeu["l1"], headers_a).status_code == 200
    assert db.execute("SELECT COUNT(*) FROM leaderboard_affichages").fetchone()[0] == 1

    assert client.delete(f"/api/leaderboards/{jeu['l1']}", headers=headers_a).status_code == 204

    assert db.execute("SELECT COUNT(*) FROM leaderboard_affichages").fetchone()[0] == 0
