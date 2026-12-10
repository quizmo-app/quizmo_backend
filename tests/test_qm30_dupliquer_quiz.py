"""Tests de recette QM-30 (docs/specs/QM-30.md) : dupliquer un quiz."""

import sqlite3
from collections.abc import Callable
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.courses.records import CourseRecord, VersionRecord
from app.courses.repository import CourseRepository
from tests.conftest import TEACHER_A, TEACHER_B
from tests.helpers import valid_quiz_payload
from tests.test_qm26_image_question import envoyer, faire_png

SeedCourse = Callable[..., tuple[CourseRecord, VersionRecord]]


@pytest.fixture
def jeu(client: TestClient, seed_course: SeedCourse, headers_a: dict[str, str]) -> dict[str, int]:
    """A : C1 (10 p, Q1 après la page 3, 3 questions) et C2 (5 p, sans quiz). B : CB."""
    c1, _ = seed_course(TEACHER_A, "C1", 10)
    c2, _ = seed_course(TEACHER_A, "C2", 5)
    cb, _ = seed_course(TEACHER_B, "CB", 8)
    q1 = client.post(
        f"/api/cours/{c1.id}/quiz", headers=headers_a, json=valid_quiz_payload(3) | {"titre": "Q1"}
    )
    assert q1.status_code == 201, q1.text
    return {"c1": c1.id, "c2": c2.id, "cb": cb.id, "q1": int(q1.json()["idQuiz"])}


def dupliquer(
    client: TestClient, id_quiz: int, corps: Any = None, headers: dict[str, str] | None = None
) -> Any:
    """POST /api/quiz/{id}/dupliquer ; sans ``headers``, l'appel part sans jeton."""
    return client.post(f"/api/quiz/{id_quiz}/dupliquer", headers=headers or {}, json=corps or {})


def lire(client: TestClient, id_quiz: int, headers: dict[str, str]) -> dict[str, Any]:
    """Le quiz tel que l'éditeur le relit."""
    reponse = client.get(f"/api/quiz/{id_quiz}", headers=headers)
    assert reponse.status_code == 200, reponse.text
    return dict(reponse.json())


def insertions(client: TestClient, id_cours: int, headers: dict[str, str]) -> list[Any]:
    """(type, id, apresPage) de chaque élément de l'aperçu du cours, dans l'ordre affiché."""
    cours = client.get(f"/api/cours/{id_cours}", headers=headers).json()
    return [
        (i["type"], i["idQuiz"] or i["idLeaderboard"], i["apresPage"]) for i in cours["insertions"]
    ]


def toute_la_base(db: sqlite3.Connection) -> dict[str, list[tuple[Any, ...]]]:
    """Le contenu de chaque table, pour vérifier que rien n'a été créé ni modifié."""
    tables = [
        row[0]
        for row in db.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
        )
    ]
    return {
        table: [tuple(r) for r in db.execute(f"SELECT * FROM {table} ORDER BY rowid")]  # noqa: S608
        for table in tables
    }


def verifier_erreur(reponse: Any, statut: int, code: str) -> None:
    """Statut et code d'erreur au format de l'équipe."""
    assert reponse.status_code == statut, reponse.text
    assert reponse.json()["erreur"] == code
    assert reponse.json()["message"]


def contenu(quiz: dict[str, Any]) -> list[tuple[Any, ...]]:
    """Ce qui doit être identique entre un quiz et sa copie (sans les identifiants)."""
    return [
        (q["ordre"], q["type"], q["enonce"], q["duree"], q["configuration"], q["image"])
        for q in quiz["questions"]
    ]


def illustrer(client: TestClient, id_quiz: int, headers: dict[str, str]) -> dict[str, Any]:
    """Ajoute une image à la première question du quiz (QM-26) ; renvoie son champ ``image``."""
    id_question = lire(client, id_quiz, headers)["questions"][0]["idQuestion"]
    reponse = envoyer(client, id_question, faire_png(), headers)
    assert reponse.status_code == 200, reponse.text
    return dict(reponse.json())


# --- Cas nominaux -------------------------------------------------------------------------


def test_rdup_01_dupliquer_dans_le_meme_cours(
    client: TestClient, jeu: dict[str, int], headers_a: dict[str, str]
) -> None:
    reponse = dupliquer(client, jeu["q1"], {}, headers_a)

    assert reponse.status_code == 201, reponse.text
    copie = reponse.json()
    assert reponse.headers["location"] == f"/api/quiz/{copie['idQuiz']}"
    assert copie == lire(client, copie["idQuiz"], headers_a)
    assert (copie["titre"], copie["idCours"]) == ("Q1 (Copie)", jeu["c1"])
    assert insertions(client, jeu["c1"], headers_a) == [
        ("QUIZ", jeu["q1"], 3),
        ("QUIZ", copie["idQuiz"], 3),
    ]


def test_rdup_01_juste_apres_q1_avant_les_elements_qui_le_suivaient(
    client: TestClient,
    jeu: dict[str, int],
    headers_a: dict[str, str],
    add_leaderboard: Callable[..., dict[str, int]],
) -> None:
    l1 = add_leaderboard(jeu["c1"], 3, "L1")["idLeaderboard"]
    l2 = add_leaderboard(jeu["c1"], 3, "L2")["idLeaderboard"]

    copie = dupliquer(client, jeu["q1"], {}, headers_a).json()

    assert insertions(client, jeu["c1"], headers_a) == [
        ("QUIZ", jeu["q1"], 3),
        ("QUIZ", copie["idQuiz"], 3),
        ("LEADERBOARD", l1, 3),
        ("LEADERBOARD", l2, 3),
    ]
    cours = client.get(f"/api/cours/{jeu['c1']}", headers=headers_a).json()
    assert [i["ordre"] for i in cours["insertions"]] == [1, 2, 3, 4]


def test_rdup_02_dupliquer_vers_un_autre_cours(
    client: TestClient, jeu: dict[str, int], headers_a: dict[str, str]
) -> None:
    c1_avant = client.get(f"/api/cours/{jeu['c1']}", headers=headers_a).json()
    q1_avant = lire(client, jeu["q1"], headers_a)

    corps = {"idCoursCible": jeu["c2"], "positionApresPage": 2}
    reponse = dupliquer(client, jeu["q1"], corps, headers_a)

    assert reponse.status_code == 201, reponse.text
    copie = reponse.json()
    assert copie["idCours"] == jeu["c2"]
    assert insertions(client, jeu["c2"], headers_a) == [("QUIZ", copie["idQuiz"], 2)]
    assert client.get(f"/api/cours/{jeu['c1']}", headers=headers_a).json() == c1_avant
    assert lire(client, jeu["q1"], headers_a) == q1_avant


def test_rdup_03_autre_cours_sans_page(
    client: TestClient, jeu: dict[str, int], headers_a: dict[str, str]
) -> None:
    copie = dupliquer(client, jeu["q1"], {"idCoursCible": jeu["c2"]}, headers_a).json()

    assert insertions(client, jeu["c2"], headers_a) == [("QUIZ", copie["idQuiz"], 5)]


def test_meme_cours_avec_une_page_explicite(
    client: TestClient, jeu: dict[str, int], headers_a: dict[str, str]
) -> None:
    copie = dupliquer(client, jeu["q1"], {"positionApresPage": 7}, headers_a).json()

    assert insertions(client, jeu["c1"], headers_a) == [
        ("QUIZ", jeu["q1"], 3),
        ("QUIZ", copie["idQuiz"], 7),
    ]


def test_source_absente_de_la_version_courante_copie_en_fin_de_support(
    client: TestClient,
    jeu: dict[str, int],
    headers_a: dict[str, str],
    db: sqlite3.Connection,
    seed_next_version: Callable[..., VersionRecord],
) -> None:
    """La nouvelle version (8 p) ne reprend pas l'insertion de Q1 : rien après quoi se placer."""
    v1 = CourseRepository(db).get_active_version(jeu["c1"])
    assert v1 is not None
    seed_next_version(jeu["c1"], v1, 8)

    copie = dupliquer(client, jeu["q1"], {}, headers_a).json()

    assert insertions(client, jeu["c1"], headers_a) == [("QUIZ", copie["idQuiz"], 8)]


def test_rdup_04_contenu_copie(
    client: TestClient, jeu: dict[str, int], headers_a: dict[str, str]
) -> None:
    image = illustrer(client, jeu["q1"], headers_a)
    source = lire(client, jeu["q1"], headers_a)

    copie = dupliquer(client, jeu["q1"], {"idCoursCible": jeu["c2"]}, headers_a).json()

    assert contenu(copie) == contenu(source)
    assert (copie["mode"], copie["dureeDefaut"]) == (source["mode"], source["dureeDefaut"])
    assert copie["idQuiz"] != source["idQuiz"]
    ids_source = {q["idQuestion"] for q in source["questions"]}
    assert ids_source.isdisjoint(q["idQuestion"] for q in copie["questions"])
    assert copie["questions"][0]["image"] == image


def test_rdup_07_image_retiree_sur_la_source(
    client: TestClient, jeu: dict[str, int], headers_a: dict[str, str]
) -> None:
    image = illustrer(client, jeu["q1"], headers_a)
    copie = dupliquer(client, jeu["q1"], {"idCoursCible": jeu["c2"]}, headers_a).json()
    id_question_source = lire(client, jeu["q1"], headers_a)["questions"][0]["idQuestion"]

    retrait = client.delete(f"/api/questions/{id_question_source}/image", headers=headers_a)

    assert retrait.status_code == 204, retrait.text
    assert lire(client, copie["idQuiz"], headers_a)["questions"][0]["image"] == image
    assert client.get(image["urlRelative"]).status_code == 200


def test_rdup_07_cours_source_supprime(
    client: TestClient, jeu: dict[str, int], headers_a: dict[str, str]
) -> None:
    image = illustrer(client, jeu["q1"], headers_a)
    copie = dupliquer(client, jeu["q1"], {"idCoursCible": jeu["c2"]}, headers_a).json()

    suppression = client.delete(f"/api/cours/{jeu['c1']}", headers=headers_a)

    assert suppression.status_code == 204, suppression.text
    assert lire(client, copie["idQuiz"], headers_a)["questions"][0]["image"] == image
    assert client.get(image["urlRelative"]).status_code == 200


def corps_modifie(quiz: dict[str, Any]) -> dict[str, Any]:
    """Corps de PUT /api/quiz/{id} (CU1.7) : titre changé, une question en moins."""
    return {
        "titre": "Modifié",
        "dureeDefaut": quiz["dureeDefaut"],
        "questions": [
            {k: q[k] for k in ("idQuestion", "type", "enonce", "duree", "configuration")}
            for q in quiz["questions"][1:]
        ],
    }


def test_rdup_05_independance_de_la_copie(
    client: TestClient, jeu: dict[str, int], headers_a: dict[str, str]
) -> None:
    q1_avant = lire(client, jeu["q1"], headers_a)
    copie = dupliquer(client, jeu["q1"], {}, headers_a).json()

    modification = client.put(
        f"/api/quiz/{copie['idQuiz']}", headers=headers_a, json=corps_modifie(copie)
    )
    assert modification.status_code == 200, modification.text
    assert lire(client, jeu["q1"], headers_a) == q1_avant

    suppression = client.delete(f"/api/quiz/{copie['idQuiz']}", headers=headers_a)
    assert suppression.status_code == 204
    assert lire(client, jeu["q1"], headers_a) == q1_avant


def test_rdup_06_independance_de_la_source(
    client: TestClient, jeu: dict[str, int], headers_a: dict[str, str]
) -> None:
    copie = dupliquer(client, jeu["q1"], {}, headers_a).json()

    corps = corps_modifie(lire(client, jeu["q1"], headers_a))
    modification = client.put(f"/api/quiz/{jeu['q1']}", headers=headers_a, json=corps)

    assert modification.status_code == 200, modification.text
    assert lire(client, copie["idQuiz"], headers_a) == copie


def test_rdup_08_pas_d_historique_copie(
    client: TestClient, jeu: dict[str, int], headers_a: dict[str, str], db: sqlite3.Connection
) -> None:
    """Q1 est joué en séance (QM-14) ; la copie n'ajoute rien hors quiz, questions, insertion."""
    seance = f"/api/cours/{jeu['c1']}/presentation"
    assert client.get(seance, headers=headers_a).status_code == 200
    # Plan : pages 1, 2, 3, puis Q1 en position 4.
    position = client.put(f"{seance}/position", headers=headers_a, json={"position": 4})
    assert position.status_code == 200, position.text
    for action in ("quiz/lancer", "quiz/cloturer", "terminer"):
        assert client.post(f"{seance}/{action}", headers=headers_a).status_code == 200, action
    avant = toute_la_base(db)

    copie = dupliquer(client, jeu["q1"], {}, headers_a).json()

    apres = toute_la_base(db)
    changees = {table for table in apres if apres[table] != avant[table]}
    assert changees == {"quizzes", "questions", "insertions"}
    assert all(len(apres[t]) > len(avant[t]) for t in changees)
    assert lire(client, copie["idQuiz"], headers_a)["titre"] == "Q1 (Copie)"


# --- Droits et erreurs --------------------------------------------------------------------


def test_rdup_09_quiz_source_d_un_autre(
    client: TestClient, jeu: dict[str, int], headers_b: dict[str, str], db: sqlite3.Connection
) -> None:
    avant = toute_la_base(db)

    reponse = dupliquer(client, jeu["q1"], {"idCoursCible": jeu["cb"]}, headers_b)

    verifier_erreur(reponse, 403, "ACCES_REFUSE")
    assert toute_la_base(db) == avant


def test_rdup_10_cours_cible_d_un_autre(
    client: TestClient, jeu: dict[str, int], headers_a: dict[str, str], db: sqlite3.Connection
) -> None:
    avant = toute_la_base(db)

    reponse = dupliquer(client, jeu["q1"], {"idCoursCible": jeu["cb"]}, headers_a)

    verifier_erreur(reponse, 403, "ACCES_REFUSE")
    assert toute_la_base(db) == avant


def test_rdup_11_source_ou_cible_inexistant(
    client: TestClient, jeu: dict[str, int], headers_a: dict[str, str], db: sqlite3.Connection
) -> None:
    avant = toute_la_base(db)

    verifier_erreur(dupliquer(client, 9999, {}, headers_a), 404, "QUIZ_INTROUVABLE")
    reponse = dupliquer(client, jeu["q1"], {"idCoursCible": 9999}, headers_a)
    verifier_erreur(reponse, 404, "COURS_INTROUVABLE")
    assert toute_la_base(db) == avant


def test_rdup_12_sans_session(
    client: TestClient, jeu: dict[str, int], db: sqlite3.Connection
) -> None:
    avant = toute_la_base(db)

    verifier_erreur(dupliquer(client, jeu["q1"], {}), 401, "NON_AUTHENTIFIE")
    assert toute_la_base(db) == avant


@pytest.mark.parametrize("page", [50, 0])
def test_rdup_13_page_cible_inexistante(
    client: TestClient,
    jeu: dict[str, int],
    headers_a: dict[str, str],
    db: sqlite3.Connection,
    page: int,
) -> None:
    avant = toute_la_base(db)

    corps = {"idCoursCible": jeu["c2"], "positionApresPage": page}
    reponse = dupliquer(client, jeu["q1"], corps, headers_a)

    verifier_erreur(reponse, 400, "VALIDATION")
    assert [(d["champ"], d["code"]) for d in reponse.json()["details"]] == [
        ("positionApresPage", "POSITION_INVALIDE")
    ]
    assert toute_la_base(db) == avant


@pytest.mark.parametrize("cible", ["c1", "c2"])
def test_cours_cible_en_seance(
    client: TestClient,
    jeu: dict[str, int],
    headers_a: dict[str, str],
    db: sqlite3.Connection,
    cible: str,
) -> None:
    assert client.get(f"/api/cours/{jeu[cible]}/presentation", headers=headers_a).status_code == 200
    avant = toute_la_base(db)

    reponse = dupliquer(client, jeu["q1"], {"idCoursCible": jeu[cible]}, headers_a)

    verifier_erreur(reponse, 409, "COURS_VERROUILLE")
    assert reponse.json()["message"] == (
        "Le cours cible est en cours de présentation. "
        "Terminez la séance avant d'y copier un quiz."
    )
    assert toute_la_base(db) == avant


def test_source_en_seance_vers_un_autre_cours(
    client: TestClient, jeu: dict[str, int], headers_a: dict[str, str]
) -> None:
    """Seul le cours cible est verrouillé : on peut copier depuis un cours présenté."""
    assert client.get(f"/api/cours/{jeu['c1']}/presentation", headers=headers_a).status_code == 200

    assert dupliquer(client, jeu["q1"], {"idCoursCible": jeu["c2"]}, headers_a).status_code == 201


@pytest.mark.parametrize(
    ("corps", "champ"),
    [
        ({"idCoursCible": "abc"}, "idCoursCible"),
        ({"idCoursCible": True}, "idCoursCible"),
        ({"idCoursCible": "2"}, "idCoursCible"),
        ({"positionApresPage": "x"}, "positionApresPage"),
        ({"positionApresPage": 2.0}, "positionApresPage"),
        # Un champ mal orthographié ne doit pas envoyer la copie dans le cours source.
        ({"idCours": 2}, "idCours"),
    ],
)
def test_corps_mal_type(
    client: TestClient,
    jeu: dict[str, int],
    headers_a: dict[str, str],
    db: sqlite3.Connection,
    corps: dict[str, Any],
    champ: str,
) -> None:
    avant = toute_la_base(db)

    reponse = dupliquer(client, jeu["q1"], corps, headers_a)

    verifier_erreur(reponse, 400, "VALIDATION")
    assert [d["champ"] for d in reponse.json()["details"]] == [champ]
    assert toute_la_base(db) == avant


def test_controles_du_quiz_source_avant_la_lecture_du_corps(
    client: TestClient, jeu: dict[str, int], headers_a: dict[str, str], headers_b: dict[str, str]
) -> None:
    invalide = {"idCoursCible": "abc"}
    verifier_erreur(dupliquer(client, 9999, invalide, headers_a), 404, "QUIZ_INTROUVABLE")
    verifier_erreur(dupliquer(client, jeu["q1"], invalide, headers_b), 403, "ACCES_REFUSE")


def test_corps_invalide_avant_le_cours_cible(
    client: TestClient, jeu: dict[str, int], headers_a: dict[str, str]
) -> None:
    corps = {"idCoursCible": 9999, "positionApresPage": "x"}

    verifier_erreur(dupliquer(client, jeu["q1"], corps, headers_a), 400, "VALIDATION")


def test_cible_d_un_autre_en_seance_donne_403(
    client: TestClient,
    jeu: dict[str, int],
    headers_a: dict[str, str],
    headers_b: dict[str, str],
) -> None:
    """Le 403 passe avant le 409 : on n'apprend pas qu'un cours d'un autre est en séance."""
    assert client.get(f"/api/cours/{jeu['cb']}/presentation", headers=headers_b).status_code == 200

    reponse = dupliquer(client, jeu["q1"], {"idCoursCible": jeu["cb"]}, headers_a)

    verifier_erreur(reponse, 403, "ACCES_REFUSE")


def test_cible_en_seance_avant_la_page_invalide(
    client: TestClient, jeu: dict[str, int], headers_a: dict[str, str]
) -> None:
    assert client.get(f"/api/cours/{jeu['c2']}/presentation", headers=headers_a).status_code == 200
    corps = {"idCoursCible": jeu["c2"], "positionApresPage": 50}

    verifier_erreur(dupliquer(client, jeu["q1"], corps, headers_a), 409, "COURS_VERROUILLE")


def test_cours_source_designe_explicitement_juste_apres_q1(
    client: TestClient,
    jeu: dict[str, int],
    headers_a: dict[str, str],
    add_leaderboard: Callable[..., dict[str, int]],
) -> None:
    l1 = add_leaderboard(jeu["c1"], 3, "L1")["idLeaderboard"]

    copie = dupliquer(client, jeu["q1"], {"idCoursCible": jeu["c1"]}, headers_a).json()

    assert insertions(client, jeu["c1"], headers_a) == [
        ("QUIZ", jeu["q1"], 3),
        ("QUIZ", copie["idQuiz"], 3),
        ("LEADERBOARD", l1, 3),
    ]
