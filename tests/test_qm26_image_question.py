"""Tests de recette QM-26 (cahier de recette du 03/12/2026) : ajouter une image à une question."""

import sqlite3
import struct
import uuid
import zlib
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from httpx import Response

from app.config import Settings
from app.courses.records import CourseRecord, VersionRecord
from app.exceptions import InternalStorageError
from app.medias import service as service_medias
from app.medias.repository import MediaRepository
from app.medias.storage import ImageStorage
from tests.conftest import TEACHER_A
from tests.helpers import make_pdf_bytes

CINQ_MO = 5 * 1024 * 1024

# --- Fichiers de test ---------------------------------------------------------------------


def _bloc_png(nom: bytes, donnees: bytes) -> bytes:
    corps = nom + donnees
    return struct.pack(">I", len(donnees)) + corps + struct.pack(">I", zlib.crc32(corps))


def faire_png(taille: int | None = None) -> bytes:
    """PNG valide de 1 pixel, complété par un bloc ancillaire pour atteindre ``taille`` octets."""
    entete = b"\x89PNG\r\n\x1a\n" + _bloc_png(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0))
    pixels = _bloc_png(b"IDAT", zlib.compress(b"\x00\xff\x00\x00"))
    fin = _bloc_png(b"IEND", b"")
    if taille is None:
        return entete + pixels + fin
    bourrage = taille - len(entete) - len(pixels) - len(fin) - 12
    return entete + _bloc_png(b"tEXt", b"x" * bourrage) + pixels + fin


def faire_jpeg() -> bytes:
    """En-tête SOI/APP0 JFIF puis marqueur de fin EOI."""
    return b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00" + b"\xff\xd9"


def faire_webp() -> bytes:
    """Conteneur RIFF/WEBP dont la taille annoncée correspond au contenu."""
    corps = b"WEBP" + b"VP8L" + struct.pack("<I", 6) + b"\x2f\x00\x00\x00\x00\x00"
    return b"RIFF" + struct.pack("<I", len(corps)) + corps


SVG = (
    b'<?xml version="1.0" encoding="UTF-8"?>\n'
    b'<svg xmlns="http://www.w3.org/2000/svg" width="10" height="10">'
    b'<rect width="10" height="10"/></svg>'
)
SVG_AVEC_SCRIPT = (
    b'<svg xmlns="http://www.w3.org/2000/svg" width="10" height="10">'
    b"<script>alert(document.cookie)</script></svg>"
)
GIF = b"GIF89a\x01\x00\x01\x00\x80\x00\x00\x00\x00\x00\xff\xff\xff!\xf9\x04\x01\x00\x00\x00\x00;"
EXE = b"MZ\x90\x00\x03\x00\x00\x00\x04\x00\x00\x00\xff\xff\x00\x00" + b"\x00" * 64


# --- Aides --------------------------------------------------------------------------------


def envoyer(
    client: TestClient,
    id_question: int,
    contenu: bytes,
    headers: dict[str, str] | None,
    nom: str = "image.png",
    mime: str = "image/png",
) -> Response:
    """Envoie POST /api/questions/{id}/image (multipart, champ ``image``)."""
    return client.post(
        f"/api/questions/{id_question}/image",
        files={"image": (nom, contenu, mime)},
        headers=headers,
    )


def verifier_erreur(reponse: Response, statut: int, code: str) -> str:
    """Vérifie statut, code et format d'erreur ; renvoie le message."""
    assert reponse.status_code == statut, reponse.text
    corps = reponse.json()
    assert corps["erreur"] == code
    assert set(corps) <= {"erreur", "message", "action"}
    assert corps["message"]
    return str(corps["message"])


def images_stockees(settings: Settings) -> list[Path]:
    """Fichiers présents dans le dossier des images."""
    dossier = settings.storage_dir / "medias"
    return sorted(f for f in dossier.iterdir() if f.is_file()) if dossier.exists() else []


def compter(db: sqlite3.Connection, table: str) -> int:
    """Nombre de lignes d'une table."""
    return int(db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0])


def image_de(client: TestClient, headers: dict[str, str], id_quiz: int, ordre: int) -> Any:
    """Champ ``image`` d'une question, tel que l'éditeur le lit (GET /api/quiz/{id})."""
    reponse = client.get(f"/api/quiz/{id_quiz}", headers=headers)
    assert reponse.status_code == 200, reponse.text
    return next(q["image"] for q in reponse.json()["questions"] if q["ordre"] == ordre)


def panne_sqlite(*_args: object, **_kwargs: object) -> None:
    """Simule une base indisponible."""
    raise sqlite3.OperationalError("database is locked")


@pytest.fixture
def quiz_q1(
    seed_course: Callable[..., tuple[CourseRecord, VersionRecord]],
    add_quiz: Callable[..., dict[str, Any]],
    headers_a: dict[str, str],
) -> dict[str, Any]:
    """Jeu de données : quiz Q1 de l'enseignant A avec 3 questions."""
    cours, _ = seed_course(TEACHER_A, "Bases de données", 10)
    quiz = add_quiz(headers_a, cours.id, 4)
    assert len(quiz["questions"]) == 3
    return quiz


@pytest.fixture
def id_question(quiz_q1: dict[str, Any]) -> int:
    """Première question de Q1."""
    return int(quiz_q1["questions"][0]["idQuestion"])


# --- Tests de recette ---------------------------------------------------------------------


def test_rimg01_ajouter_un_png(
    client: TestClient, headers_a: dict[str, str], quiz_q1: dict[str, Any], id_question: int
) -> None:
    png = faire_png(1024 * 1024)
    reponse = envoyer(client, id_question, png, headers_a)

    assert reponse.status_code == 200, reponse.text
    corps = reponse.json()
    assert set(corps) == {"idMedia", "urlRelative"}
    assert isinstance(corps["idMedia"], int)

    # Miniature dans l'éditeur : la question porte l'image.
    assert image_de(client, headers_a, quiz_q1["idQuiz"], 1) == corps
    assert image_de(client, headers_a, quiz_q1["idQuiz"], 2) is None

    # Rendu dans l'aperçu étudiant : l'URL se lit sans jeton.
    rendu = client.get(corps["urlRelative"])
    assert rendu.status_code == 200
    assert rendu.headers["content-type"] == "image/png"
    assert rendu.content == png


@pytest.mark.parametrize(
    ("contenu", "nom", "mime", "type_attendu"),
    [
        (faire_jpeg(), "photo.jpg", "image/jpeg", "image/jpeg"),
        (faire_webp(), "photo.webp", "image/webp", "image/webp"),
        (SVG, "schema.svg", "image/svg+xml", "image/svg+xml"),
    ],
    ids=["jpeg", "webp", "svg"],
)
def test_rimg02_autres_formats_autorises(
    client: TestClient,
    headers_a: dict[str, str],
    id_question: int,
    contenu: bytes,
    nom: str,
    mime: str,
    type_attendu: str,
) -> None:
    reponse = envoyer(client, id_question, contenu, headers_a, nom, mime)

    assert reponse.status_code == 200, reponse.text
    rendu = client.get(reponse.json()["urlRelative"])
    assert rendu.headers["content-type"].startswith(type_attendu)


def test_rimg03_taille_limite(
    client: TestClient, headers_a: dict[str, str], id_question: int
) -> None:
    png = faire_png(CINQ_MO)
    assert len(png) == CINQ_MO

    assert envoyer(client, id_question, png, headers_a).status_code == 200


def test_rimg04_trop_lourd(
    client: TestClient,
    headers_a: dict[str, str],
    id_question: int,
    db: sqlite3.Connection,
    settings: Settings,
) -> None:
    png = faire_png(CINQ_MO + 1)

    message = verifier_erreur(
        envoyer(client, id_question, png, headers_a), 413, "FICHIER_TROP_VOLUMINEUX"
    )

    assert "5 Mo" in message
    assert images_stockees(settings) == []
    assert compter(db, "medias") == 0


@pytest.mark.parametrize(
    ("contenu", "nom", "mime"),
    [(GIF, "anim.gif", "image/gif"), (make_pdf_bytes(1), "cours.pdf", "application/pdf")],
    ids=["gif", "pdf"],
)
def test_rimg05_format_refuse(
    client: TestClient,
    headers_a: dict[str, str],
    id_question: int,
    db: sqlite3.Connection,
    settings: Settings,
    contenu: bytes,
    nom: str,
    mime: str,
) -> None:
    message = verifier_erreur(
        envoyer(client, id_question, contenu, headers_a, nom, mime),
        415,
        "FORMAT_IMAGE_REFUSE",
    )

    for format_accepte in ("PNG", "JPEG", "WebP", "SVG"):
        assert format_accepte in message
    assert images_stockees(settings) == []
    assert compter(db, "medias") == 0


def test_rimg06_fausse_extension(
    client: TestClient,
    headers_a: dict[str, str],
    id_question: int,
    db: sqlite3.Connection,
    settings: Settings,
) -> None:
    reponse = envoyer(client, id_question, EXE, headers_a, "image.png", "image/png")

    verifier_erreur(reponse, 415, "FORMAT_IMAGE_REFUSE")
    assert images_stockees(settings) == []
    assert compter(db, "medias") == 0


def test_rimg07_fichier_corrompu(
    client: TestClient,
    headers_a: dict[str, str],
    id_question: int,
    db: sqlite3.Connection,
    settings: Settings,
) -> None:
    png = faire_png(4096)
    tronque = png[: len(png) // 2]

    verifier_erreur(envoyer(client, id_question, tronque, headers_a), 415, "IMAGE_ILLISIBLE")
    assert images_stockees(settings) == []
    assert compter(db, "medias") == 0


def test_rimg08_stockage(
    client: TestClient, headers_a: dict[str, str], id_question: int, settings: Settings
) -> None:
    url = envoyer(client, id_question, faire_png(), headers_a).json()["urlRelative"]

    [fichier] = images_stockees(settings)
    assert str(uuid.UUID(fichier.name)) == fichier.name  # nommé par un UUID, rien d'autre
    assert url == f"/api/medias/{fichier.name}"  # URL relative, ni domaine ni chemin disque
    assert "://" not in url
    assert str(settings.storage_dir) not in url


def test_rimg09_remplacer_une_image(
    client: TestClient,
    headers_a: dict[str, str],
    quiz_q1: dict[str, Any],
    id_question: int,
    db: sqlite3.Connection,
    settings: Settings,
) -> None:
    ancienne = envoyer(client, id_question, faire_png(), headers_a).json()
    [ancien_fichier] = images_stockees(settings)

    nouvelle = envoyer(client, id_question, faire_jpeg(), headers_a, "b.jpg", "image/jpeg")

    assert nouvelle.status_code == 200, nouvelle.text
    assert image_de(client, headers_a, quiz_q1["idQuiz"], 1) == nouvelle.json()
    assert not ancien_fichier.exists()
    assert len(images_stockees(settings)) == 1
    assert compter(db, "medias") == 1
    assert client.get(ancienne["urlRelative"]).status_code == 404


def test_rimg10_remplacer_une_image_partagee(
    client: TestClient,
    headers_a: dict[str, str],
    quiz_q1: dict[str, Any],
    id_question: int,
    seed_uninserted_quiz: Callable[..., int],
    db: sqlite3.Connection,
    settings: Settings,
) -> None:
    ancienne = envoyer(client, id_question, faire_png(), headers_a).json()
    # Quiz dupliqué (QM-30) : sa question pointe sur la même image.
    copie = seed_uninserted_quiz(quiz_q1["idCours"], "Copie de Q1", 1)
    id_question_copie = int(
        db.execute("SELECT id FROM questions WHERE quiz_id = ?", (copie,)).fetchone()[0]
    )
    db.execute(
        "INSERT INTO question_medias (question_id, media_id) VALUES (?, ?)",
        (id_question_copie, ancienne["idMedia"]),
    )

    assert envoyer(client, id_question, faire_jpeg(), headers_a).status_code == 200

    assert len(images_stockees(settings)) == 2
    assert image_de(client, headers_a, copie, 1) == ancienne
    assert client.get(ancienne["urlRelative"]).status_code == 200


def test_rimg11_retirer_l_image(
    client: TestClient,
    headers_a: dict[str, str],
    quiz_q1: dict[str, Any],
    id_question: int,
    db: sqlite3.Connection,
    settings: Settings,
) -> None:
    envoyer(client, id_question, faire_png(), headers_a)

    reponse = client.delete(f"/api/questions/{id_question}/image", headers=headers_a)

    assert reponse.status_code == 204
    assert image_de(client, headers_a, quiz_q1["idQuiz"], 1) is None
    assert images_stockees(settings) == []
    assert compter(db, "medias") == 0
    # Retirer une image absente ne change rien.
    deuxieme = client.delete(f"/api/questions/{id_question}/image", headers=headers_a)
    assert deuxieme.status_code == 204


def test_rimg12_quiz_d_un_autre_enseignant(
    client: TestClient,
    headers_a: dict[str, str],
    headers_b: dict[str, str],
    quiz_q1: dict[str, Any],
    id_question: int,
    db: sqlite3.Connection,
    settings: Settings,
) -> None:
    verifier_erreur(envoyer(client, id_question, faire_png(), headers_b), 403, "ACCES_REFUSE")
    assert images_stockees(settings) == []
    assert compter(db, "medias") == 0

    # B ne peut pas non plus retirer l'image de A.
    image = envoyer(client, id_question, faire_png(), headers_a).json()
    reponse = client.delete(f"/api/questions/{id_question}/image", headers=headers_b)
    verifier_erreur(reponse, 403, "ACCES_REFUSE")
    assert len(images_stockees(settings)) == 1
    assert image_de(client, headers_a, quiz_q1["idQuiz"], 1) == image


def test_rimg13_question_inexistante(client: TestClient, headers_a: dict[str, str]) -> None:
    verifier_erreur(envoyer(client, 9999, faire_png(), headers_a), 404, "QUESTION_INTROUVABLE")
    reponse = client.delete("/api/questions/9999/image", headers=headers_a)
    verifier_erreur(reponse, 404, "QUESTION_INTROUVABLE")


def test_rimg14_sans_session(client: TestClient, id_question: int) -> None:
    verifier_erreur(envoyer(client, id_question, faire_png(), None), 401, "NON_AUTHENTIFIE")
    reponse = client.delete(f"/api/questions/{id_question}/image")
    verifier_erreur(reponse, 401, "NON_AUTHENTIFIE")


def test_rimg15_erreur_d_ecriture_disque(
    client: TestClient,
    headers_a: dict[str, str],
    quiz_q1: dict[str, Any],
    id_question: int,
    settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ancienne = envoyer(client, id_question, faire_png(), headers_a).json()
    [ancien_fichier] = images_stockees(settings)
    enregistrer = ImageStorage.enregistrer

    def disque_plein(self: ImageStorage, id_fichier: str, contenu: bytes) -> None:
        enregistrer(self, id_fichier, contenu[:10])  # écriture partielle, puis panne
        raise OSError("No space left on device")

    monkeypatch.setattr(ImageStorage, "enregistrer", disque_plein)

    reponse = envoyer(client, id_question, faire_jpeg(), headers_a)

    verifier_erreur(reponse, 503, "BDD_INDISPONIBLE")
    assert image_de(client, headers_a, quiz_q1["idQuiz"], 1) == ancienne
    assert images_stockees(settings) == [ancien_fichier]


def test_rimg15_erreur_d_ecriture_base(
    client: TestClient,
    headers_a: dict[str, str],
    quiz_q1: dict[str, Any],
    id_question: int,
    db: sqlite3.Connection,
    settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(MediaRepository, "associer", panne_sqlite)

    verifier_erreur(envoyer(client, id_question, faire_png(), headers_a), 503, "BDD_INDISPONIBLE")
    assert image_de(client, headers_a, quiz_q1["idQuiz"], 1) is None
    assert compter(db, "medias") == 0
    assert images_stockees(settings) == []


def test_rimg15_commit_en_echec_apres_ecriture(
    client: TestClient,
    headers_a: dict[str, str],
    quiz_q1: dict[str, Any],
    id_question: int,
    db: sqlite3.Connection,
    settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ancienne = envoyer(client, id_question, faire_png(), headers_a).json()
    [ancien_fichier] = images_stockees(settings)

    @contextmanager
    def commit_en_panne(connexion: sqlite3.Connection) -> Iterator[sqlite3.Connection]:
        connexion.execute("BEGIN IMMEDIATE")
        try:
            yield connexion  # écritures en base et du fichier, puis le COMMIT échoue
        finally:
            connexion.execute("ROLLBACK")
        raise InternalStorageError()

    monkeypatch.setattr(service_medias, "transaction", commit_en_panne)

    verifier_erreur(envoyer(client, id_question, faire_jpeg(), headers_a), 503, "BDD_INDISPONIBLE")
    assert image_de(client, headers_a, quiz_q1["idQuiz"], 1) == ancienne
    assert images_stockees(settings) == [ancien_fichier]
    assert compter(db, "medias") == 1


def test_rimg15_erreur_base_au_retrait(
    client: TestClient,
    headers_a: dict[str, str],
    quiz_q1: dict[str, Any],
    id_question: int,
    settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    image = envoyer(client, id_question, faire_png(), headers_a).json()
    monkeypatch.setattr(MediaRepository, "dissocier", panne_sqlite)

    reponse = client.delete(f"/api/questions/{id_question}/image", headers=headers_a)

    verifier_erreur(reponse, 503, "BDD_INDISPONIBLE")
    assert image_de(client, headers_a, quiz_q1["idQuiz"], 1) == image
    assert len(images_stockees(settings)) == 1


def test_rimg16_svg_avec_script(
    client: TestClient, headers_a: dict[str, str], id_question: int
) -> None:
    reponse = envoyer(client, id_question, SVG_AVEC_SCRIPT, headers_a, "x.svg", "image/svg+xml")
    assert reponse.status_code == 200, reponse.text

    rendu = client.get(reponse.json()["urlRelative"])

    # Même ouvert directement dans le navigateur, le document est isolé et sans script.
    politique = rendu.headers["content-security-policy"]
    assert "default-src 'none'" in politique
    assert "sandbox" in politique
    assert rendu.headers["x-content-type-options"] == "nosniff"
    assert rendu.headers["content-type"].startswith("image/svg+xml")


# --- Cas limites hors cahier ---------------------------------------------------------------


def test_ordre_des_controles(
    client: TestClient,
    headers_a: dict[str, str],
    headers_b: dict[str, str],
    id_question: int,
    settings: Settings,
) -> None:
    # 404 et 403 passent avant les contrôles du fichier (400, 413, 415).
    trop_lourd = faire_png(CINQ_MO + 1)
    verifier_erreur(envoyer(client, id_question, trop_lourd, headers_b), 403, "ACCES_REFUSE")
    verifier_erreur(envoyer(client, id_question, GIF, headers_b), 403, "ACCES_REFUSE")
    verifier_erreur(envoyer(client, 9999, trop_lourd, headers_a), 404, "QUESTION_INTROUVABLE")
    sans_fichier = client.post(f"/api/questions/{id_question}/image", headers=headers_b)
    verifier_erreur(sans_fichier, 403, "ACCES_REFUSE")
    # 413 passe avant 415.
    gif_trop_lourd = GIF + b"\x00" * CINQ_MO
    reponse = envoyer(client, id_question, gif_trop_lourd, headers_a)
    verifier_erreur(reponse, 413, "FICHIER_TROP_VOLUMINEUX")
    assert images_stockees(settings) == []


def test_image_manquante(client: TestClient, headers_a: dict[str, str], id_question: int) -> None:
    reponse = client.post(f"/api/questions/{id_question}/image", headers=headers_a)
    verifier_erreur(reponse, 400, "FICHIER_MANQUANT")


def test_svg_avec_entites_refuse(
    client: TestClient, headers_a: dict[str, str], id_question: int
) -> None:
    bombe = (
        b'<?xml version="1.0"?><!DOCTYPE svg [<!ENTITY a "aaaaaaaaaa">]>'
        b'<svg xmlns="http://www.w3.org/2000/svg">&a;</svg>'
    )
    reponse = envoyer(client, id_question, bombe, headers_a, "x.svg", "image/svg+xml")
    verifier_erreur(reponse, 415, "IMAGE_ILLISIBLE")


def test_supprimer_un_cours_garde_une_image_partagee(
    client: TestClient,
    headers_a: dict[str, str],
    id_question: int,
    quiz_q1: dict[str, Any],
    seed_course: Callable[..., tuple[CourseRecord, VersionRecord]],
    seed_uninserted_quiz: Callable[..., int],
    db: sqlite3.Connection,
    settings: Settings,
) -> None:
    image = envoyer(client, id_question, faire_png(), headers_a).json()
    autre_cours, _ = seed_course(TEACHER_A, "Réseaux", 5)
    copie = seed_uninserted_quiz(autre_cours.id, "Copie de Q1", 1)
    db.execute(
        "INSERT INTO question_medias (question_id, media_id)"
        " SELECT id, ? FROM questions WHERE quiz_id = ?",
        (image["idMedia"], copie),
    )

    assert client.delete(f"/api/cours/{quiz_q1['idCours']}", headers=headers_a).status_code == 204

    assert client.get(image["urlRelative"]).status_code == 200
    assert image_de(client, headers_a, copie, 1) == image
    assert len(images_stockees(settings)) == 1


def test_image_inconnue(client: TestClient) -> None:
    verifier_erreur(client.get(f"/api/medias/{uuid.uuid4()}"), 404, "IMAGE_INTROUVABLE")
    verifier_erreur(client.get("/api/medias/abc"), 404, "IMAGE_INTROUVABLE")
