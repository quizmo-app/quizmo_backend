"""Tests de recette CU1.7 (docs/specs/CU1.7.md) : modifier, déplacer ou supprimer un quiz."""

import sqlite3
from collections.abc import Callable
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.courses.records import CourseRecord, VersionRecord
from app.database import connect
from app.courses.repository import CourseRepository
from app.quizzes import service as service_quiz
from tests.conftest import TEACHER_A

SeedCourse = Callable[..., tuple[CourseRecord, VersionRecord]]


def qcm(enonce: str) -> dict[str, Any]:
    """Une question QCM de 20 s dont la bonne réponse est « a »."""
    return {
        "type": "QCM",
        "enonce": enonce,
        "duree": 20,
        "configuration": {
            "options": [
                {"id": "a", "libelle": "Oui", "correcte": True},
                {"id": "b", "libelle": "Non", "correcte": False},
            ],
            "choixMultiple": False,
        },
    }


@pytest.fixture
def jeu(
    client: TestClient,
    seed_course: SeedCourse,
    add_quiz: Callable[..., dict[str, Any]],
    headers_a: dict[str, str],
) -> dict[str, int]:
    """C1 (10 p) de A : Q1 après la page 3 (3 QCM, 20 s), Q2 après la page 8."""
    c1, _ = seed_course(TEACHER_A, "C1", 10)
    q1 = client.post(
        f"/api/cours/{c1.id}/quiz",
        headers=headers_a,
        json={
            "titre": "Q1",
            "dureeDefaut": 20,
            "apresPage": 3,
            "questions": [qcm("Question 1"), qcm("Question 2"), qcm("Question 3")],
        },
    )
    assert q1.status_code == 201, q1.text
    q2 = add_quiz(headers_a, c1.id, 8)
    return {"c1": c1.id, "q1": int(q1.json()["idQuiz"]), "q2": int(q2["idQuiz"])}


def lire(client: TestClient, id_quiz: int, headers: dict[str, str]) -> dict[str, Any]:
    """Le quiz tel que l'éditeur le relit."""
    reponse = client.get(f"/api/quiz/{id_quiz}", headers=headers)
    assert reponse.status_code == 200, reponse.text
    return dict(reponse.json())


def edition(quiz: dict[str, Any]) -> dict[str, Any]:
    """Corps de PUT /api/quiz/{id} reprenant le quiz relu, questions identifiées."""
    return {
        "titre": quiz["titre"],
        "dureeDefaut": quiz["dureeDefaut"],
        "questions": [
            {k: q[k] for k in ("idQuestion", "type", "enonce", "duree", "configuration")}
            for q in quiz["questions"]
        ],
    }


def modifier(
    client: TestClient, id_quiz: int, corps: Any, headers: dict[str, str] | None = None
) -> Any:
    """PUT /api/quiz/{id} ; sans ``headers``, l'appel part sans jeton."""
    return client.put(f"/api/quiz/{id_quiz}", headers=headers or {}, json=corps)


def contenu_en_base(db: sqlite3.Connection) -> list[list[tuple[Any, ...]]]:
    """Toutes les lignes des tables touchées par CU1.7."""
    return [
        [tuple(r) for r in db.execute(f"SELECT * FROM {table} ORDER BY id")]  # noqa: S608
        for table in ("quizzes", "questions", "insertions")
    ]


def apres_page(client: TestClient, id_cours: int, id_quiz: int, headers: dict[str, str]) -> int:
    """Page après laquelle le quiz apparaît dans l'aperçu du cours."""
    cours = client.get(f"/api/cours/{id_cours}", headers=headers).json()
    (insertion,) = [i for i in cours["insertions"] if i["idQuiz"] == id_quiz]
    return int(insertion["apresPage"])


def verifier_erreur(reponse: Any, statut: int, code: str) -> None:
    """Statut et code d'erreur au format de l'équipe."""
    assert reponse.status_code == statut, reponse.text
    assert reponse.json()["erreur"] == code
    assert reponse.json()["message"]


def demarrer_presentation(client: TestClient, id_cours: int, headers: dict[str, str]) -> None:
    """Le cours passe en séance (QM-14)."""
    assert client.get(f"/api/cours/{id_cours}/presentation", headers=headers).status_code == 200


# --- PUT /api/quiz/{idQuiz} ---------------------------------------------------------------


def test_r17_01_modifier_le_titre_et_la_duree(
    client: TestClient, jeu: dict[str, int], headers_a: dict[str, str]
) -> None:
    corps = edition(lire(client, jeu["q1"], headers_a))
    corps |= {"titre": "  Q1 corrigé ", "dureeDefaut": 45}

    reponse = modifier(client, jeu["q1"], corps, headers_a)

    assert reponse.status_code == 200, reponse.text
    assert (reponse.json()["titre"], reponse.json()["dureeDefaut"]) == ("Q1 corrigé", 45)
    assert reponse.json() == lire(client, jeu["q1"], headers_a)
    assert reponse.json()["insertion"]["apresPage"] == 3
    apercu = client.get(f"/api/cours/{jeu['c1']}", headers=headers_a).json()
    assert [i["titre"] for i in apercu["insertions"] if i["idQuiz"] == jeu["q1"]] == ["Q1 corrigé"]


def test_r17_02_ajouter_supprimer_reordonner_des_questions(
    client: TestClient, jeu: dict[str, int], headers_a: dict[str, str], db: sqlite3.Connection
) -> None:
    corps = edition(lire(client, jeu["q1"], headers_a))
    un, deux, trois = corps["questions"]
    # On supprime la 2, on inverse la 1 et la 3, on ajoute une question à la fin.
    corps["questions"] = [trois, un, qcm("Question 4")]

    reponse = modifier(client, jeu["q1"], corps, headers_a)

    assert reponse.status_code == 200, reponse.text
    relu = lire(client, jeu["q1"], headers_a)
    assert relu == reponse.json()
    assert [q["enonce"] for q in relu["questions"]] == ["Question 3", "Question 1", "Question 4"]
    assert [q["ordre"] for q in relu["questions"]] == [1, 2, 3]
    ids_relus = [q["idQuestion"] for q in relu["questions"]]
    assert ids_relus[:2] == [trois["idQuestion"], un["idQuestion"]]
    assert ids_relus[2] not in {un["idQuestion"], deux["idQuestion"]}
    supprimee = db.execute("SELECT 1 FROM questions WHERE id = ?", (deux["idQuestion"],))
    assert supprimee.fetchone() is None


def corps_invalide(client: TestClient, id_quiz: int, headers: dict[str, str]) -> dict[str, Any]:
    """Titre vide, première question sans bonne réponse, durée invalide."""
    corps = edition(lire(client, id_quiz, headers)) | {"titre": "  ", "dureeDefaut": 0}
    for option in corps["questions"][0]["configuration"]["options"]:
        option["correcte"] = False
    return corps


def test_r17_03_regles_de_gestion_non_respectees(
    client: TestClient, jeu: dict[str, int], headers_a: dict[str, str], db: sqlite3.Connection
) -> None:
    avant = contenu_en_base(db)

    reponse = modifier(client, jeu["q1"], corps_invalide(client, jeu["q1"], headers_a), headers_a)

    verifier_erreur(reponse, 400, "VALIDATION")
    assert {d["champ"]: d["code"] for d in reponse.json()["details"]} == {
        "titre": "CHAMP_OBLIGATOIRE",
        "dureeDefaut": "DUREE_INVALIDE",
        "questions[0].configuration.options": "QCM_AUCUNE_BONNE_REPONSE",
    }
    assert contenu_en_base(db) == avant


def test_r17_04_correction_apres_erreur(
    client: TestClient, jeu: dict[str, int], headers_a: dict[str, str], db: sqlite3.Connection
) -> None:
    corps = edition(lire(client, jeu["q1"], headers_a)) | {"titre": "Q1 bis"}
    invalide = corps_invalide(client, jeu["q1"], headers_a)
    assert modifier(client, jeu["q1"], invalide, headers_a).status_code == 400

    reponse = modifier(client, jeu["q1"], corps, headers_a)

    assert reponse.status_code == 200, reponse.text
    assert db.execute("SELECT COUNT(*) FROM quizzes").fetchone()[0] == 2
    nb_questions = db.execute("SELECT COUNT(*) FROM questions WHERE quiz_id = ?", (jeu["q1"],))
    assert nb_questions.fetchone()[0] == 3
    assert [q["idQuestion"] for q in reponse.json()["questions"]] == [
        q["idQuestion"] for q in corps["questions"]
    ]


@pytest.mark.parametrize("cas", ["autre quiz", "inconnue", "en double"])
def test_id_question_qui_n_est_pas_dans_ce_quiz(
    client: TestClient,
    jeu: dict[str, int],
    headers_a: dict[str, str],
    db: sqlite3.Connection,
    cas: str,
) -> None:
    corps = edition(lire(client, jeu["q1"], headers_a))
    questions = corps["questions"]
    if cas == "autre quiz":
        q2 = lire(client, jeu["q2"], headers_a)
        questions[2]["idQuestion"] = q2["questions"][0]["idQuestion"]
    elif cas == "inconnue":
        questions[2]["idQuestion"] = 999999
    else:
        questions[2]["idQuestion"] = questions[0]["idQuestion"]
    avant = contenu_en_base(db)

    reponse = modifier(client, jeu["q1"], corps, headers_a)

    verifier_erreur(reponse, 400, "VALIDATION")
    assert [d["champ"] for d in reponse.json()["details"]] == ["questions[2].idQuestion"]
    assert contenu_en_base(db) == avant


def test_id_question_verifie_sous_le_verrou_d_ecriture(
    client: TestClient,
    jeu: dict[str, int],
    headers_a: dict[str, str],
    db: sqlite3.Connection,
    settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Une question supprimée par un autre envoi juste avant notre transaction est refusée."""
    corps = edition(lire(client, jeu["q1"], headers_a))
    supprimee = corps["questions"][1]["idQuestion"]
    transaction_reelle = service_quiz.transaction

    def transaction_apres_un_autre_envoi(connexion: sqlite3.Connection) -> Any:
        autre_envoi = connect(settings.database_path)
        autre_envoi.execute("DELETE FROM questions WHERE id = ?", (supprimee,))
        autre_envoi.close()
        return transaction_reelle(connexion)

    monkeypatch.setattr(service_quiz, "transaction", transaction_apres_un_autre_envoi)

    reponse = modifier(client, jeu["q1"], corps, headers_a)

    verifier_erreur(reponse, 400, "VALIDATION")
    assert [d["champ"] for d in reponse.json()["details"]] == ["questions[1].idQuestion"]
    assert nb_lignes(db, "questions", "quiz_id", jeu["q1"]) == 2


def test_creation_ignore_id_question(
    client: TestClient, jeu: dict[str, int], headers_a: dict[str, str]
) -> None:
    """Non-régression QM-12 : ``idQuestion`` n'existe qu'en modification."""
    corps = {"titre": "Q3", "dureeDefaut": 20, "apresPage": 5, "questions": [qcm("Question")]}
    corps["questions"][0]["idQuestion"] = "abc"

    reponse = client.post(f"/api/cours/{jeu['c1']}/quiz", headers=headers_a, json=corps)

    assert reponse.status_code == 201, reponse.text


def test_r17_05_quiz_d_un_autre_enseignant(
    client: TestClient,
    jeu: dict[str, int],
    headers_a: dict[str, str],
    headers_b: dict[str, str],
    db: sqlite3.Connection,
) -> None:
    corps = edition(lire(client, jeu["q1"], headers_a)) | {"titre": "Piraté"}
    avant = contenu_en_base(db)

    verifier_erreur(modifier(client, jeu["q1"], corps, headers_b), 403, "ACCES_REFUSE")
    assert contenu_en_base(db) == avant


@pytest.mark.usefixtures("jeu")
def test_r17_06_quiz_inexistant(client: TestClient, headers_a: dict[str, str]) -> None:
    verifier_erreur(modifier(client, 9999, {}, headers_a), 404, "QUIZ_INTROUVABLE")
    verifier_erreur(client.delete("/api/quiz/9999", headers=headers_a), 404, "QUIZ_INTROUVABLE")


def test_r17_07_sans_session(
    client: TestClient, jeu: dict[str, int], headers_a: dict[str, str], db: sqlite3.Connection
) -> None:
    corps = edition(lire(client, jeu["q1"], headers_a))
    avant = contenu_en_base(db)

    verifier_erreur(modifier(client, jeu["q1"], corps), 401, "NON_AUTHENTIFIE")
    verifier_erreur(client.delete(f"/api/quiz/{jeu['q1']}"), 401, "NON_AUTHENTIFIE")
    assert contenu_en_base(db) == avant


def test_r17_08_cours_en_seance(
    client: TestClient, jeu: dict[str, int], headers_a: dict[str, str], db: sqlite3.Connection
) -> None:
    corps = edition(lire(client, jeu["q1"], headers_a)) | {"titre": "Pendant la séance"}
    demarrer_presentation(client, jeu["c1"], headers_a)
    avant = contenu_en_base(db)

    verifier_erreur(modifier(client, jeu["q1"], corps, headers_a), 409, "COURS_VERROUILLE")
    assert contenu_en_base(db) == avant


def test_modification_possible_apres_la_seance(
    client: TestClient, jeu: dict[str, int], headers_a: dict[str, str]
) -> None:
    corps = edition(lire(client, jeu["q1"], headers_a)) | {"titre": "Après la séance"}
    demarrer_presentation(client, jeu["c1"], headers_a)
    fin = client.post(f"/api/cours/{jeu['c1']}/presentation/terminer", headers=headers_a)
    assert fin.status_code == 200

    assert modifier(client, jeu["q1"], corps, headers_a).status_code == 200


def test_controles_d_acces_avant_la_validation_du_corps(
    client: TestClient, jeu: dict[str, int], headers_a: dict[str, str], headers_b: dict[str, str]
) -> None:
    """Un corps invalide ne masque pas 404, 403 ni 409 : le corps n'est lu qu'ensuite."""
    verifier_erreur(modifier(client, 9999, "pas un quiz", headers_a), 404, "QUIZ_INTROUVABLE")
    verifier_erreur(modifier(client, jeu["q1"], "pas un quiz", headers_b), 403, "ACCES_REFUSE")
    demarrer_presentation(client, jeu["c1"], headers_a)
    verifier_erreur(modifier(client, jeu["q1"], "pas un quiz", headers_a), 409, "COURS_VERROUILLE")


# --- Déplacement : PUT /api/cours/{idCours}/structure (QM-17) -----------------------------


def deplacer(client: TestClient, jeu: dict[str, int], page: int, headers: dict[str, str]) -> Any:
    """Déplace Q1 après ``page`` par la route de structure de QM-17."""
    id_insertion = lire(client, jeu["q1"], headers)["insertion"]["idInsertion"]
    return client.put(
        f"/api/cours/{jeu['c1']}/structure",
        headers=headers,
        json=[{"idInsertion": id_insertion, "apresPage": page}],
    )


def test_r17_09_deplacer_un_quiz(
    client: TestClient, jeu: dict[str, int], headers_a: dict[str, str]
) -> None:
    reponse = deplacer(client, jeu, 5, headers_a)

    assert reponse.status_code == 200, reponse.text
    assert apres_page(client, jeu["c1"], jeu["q1"], headers_a) == 5
    assert lire(client, jeu["q1"], headers_a)["insertion"]["apresPage"] == 5


@pytest.mark.parametrize("page", [0, 11])
def test_r17_10_position_invalide(
    client: TestClient, jeu: dict[str, int], headers_a: dict[str, str], page: int
) -> None:
    verifier_erreur(deplacer(client, jeu, page, headers_a), 422, "POSITION_INVALIDE")
    assert apres_page(client, jeu["c1"], jeu["q1"], headers_a) == 3


# --- DELETE /api/quiz/{idQuiz} ------------------------------------------------------------


def nb_lignes(db: sqlite3.Connection, table: str, colonne: str, valeur: int) -> int:
    """Nombre de lignes de ``table`` dont ``colonne`` vaut ``valeur``."""
    requete = f"SELECT COUNT(*) FROM {table} WHERE {colonne} = ?"  # noqa: S608
    return int(db.execute(requete, (valeur,)).fetchone()[0])


def test_r17_11_supprimer_avec_confirmation(
    client: TestClient, jeu: dict[str, int], headers_a: dict[str, str], db: sqlite3.Connection
) -> None:
    q1_avant = lire(client, jeu["q1"], headers_a)

    reponse = client.delete(f"/api/quiz/{jeu['q2']}", headers=headers_a)

    assert reponse.status_code == 204
    assert reponse.content == b""
    relu = client.get(f"/api/quiz/{jeu['q2']}", headers=headers_a)
    verifier_erreur(relu, 404, "QUIZ_INTROUVABLE")
    apercu = client.get(f"/api/cours/{jeu['c1']}", headers=headers_a).json()
    assert [i["idQuiz"] for i in apercu["insertions"]] == [jeu["q1"]]
    assert nb_lignes(db, "questions", "quiz_id", jeu["q2"]) == 0
    assert nb_lignes(db, "insertions", "id_quiz", jeu["q2"]) == 0
    assert lire(client, jeu["q1"], headers_a) == q1_avant


def test_supprimer_retire_le_quiz_de_toutes_les_versions(
    client: TestClient,
    jeu: dict[str, int],
    headers_a: dict[str, str],
    db: sqlite3.Connection,
    seed_next_version: Callable[..., VersionRecord],
) -> None:
    """L'insertion de la version archivée disparaît aussi, pas seulement celle de la courante."""
    depot = CourseRepository(db)
    v1 = depot.get_active_version(jeu["c1"])
    assert v1 is not None
    v2 = seed_next_version(jeu["c1"], v1, 10)
    depot.add_insertion(jeu["c1"], v2.id, "QUIZ", jeu["q2"], 8, v2.page_fingerprints[7])
    assert nb_lignes(db, "insertions", "id_quiz", jeu["q2"]) == 2

    assert client.delete(f"/api/quiz/{jeu['q2']}", headers=headers_a).status_code == 204
    assert nb_lignes(db, "insertions", "id_quiz", jeu["q2"]) == 0


def test_r17_13_supprimer_en_seance(
    client: TestClient, jeu: dict[str, int], headers_a: dict[str, str], db: sqlite3.Connection
) -> None:
    demarrer_presentation(client, jeu["c1"], headers_a)
    avant = contenu_en_base(db)

    reponse = client.delete(f"/api/quiz/{jeu['q2']}", headers=headers_a)
    verifier_erreur(reponse, 409, "COURS_VERROUILLE")
    assert contenu_en_base(db) == avant


def test_r17_14_supprimer_le_quiz_d_un_autre(
    client: TestClient,
    jeu: dict[str, int],
    headers_b: dict[str, str],
    db: sqlite3.Connection,
) -> None:
    avant = contenu_en_base(db)

    verifier_erreur(client.delete(f"/api/quiz/{jeu['q1']}", headers=headers_b), 403, "ACCES_REFUSE")
    assert contenu_en_base(db) == avant
