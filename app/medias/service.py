"""Logique métier de QM-26 : ajouter, remplacer, retirer et lire l'image d'une question."""

import sqlite3
from pathlib import Path
from uuid import uuid4

from app.database import transaction
from app.exceptions import (
    AccessDeniedError,
    DatabaseUnavailableError,
    FileMissingError,
    FileTooLargeError,
    InternalStorageError,
    MediaNotFoundError,
    QuestionNotFoundError,
)
from app.medias import images
from app.medias.repository import MediaRecord, MediaRepository
from app.medias.storage import ImageStorage

TAILLE_MAX_OCTETS = 5 * 1024 * 1024


def verifier_question(depot: MediaRepository, enseignant: str, id_question: int) -> None:
    """Question existante (404) et à l'enseignant (403) : vérifié avant le fichier."""
    try:
        proprietaire = depot.proprietaire_question(id_question)
    except sqlite3.Error as erreur:
        raise DatabaseUnavailableError() from erreur
    if proprietaire is None:
        raise QuestionNotFoundError()
    if proprietaire != enseignant:
        raise AccessDeniedError()


def controler_image(contenu: bytes | None) -> str:
    """Présence (400), taille (413), puis format et intégrité (415). Renvoie le type MIME."""
    if contenu is None:
        raise FileMissingError("Veuillez choisir une image.")
    if len(contenu) > TAILLE_MAX_OCTETS:
        raise FileTooLargeError(
            f"L'image dépasse la taille maximale autorisée ({TAILLE_MAX_OCTETS // 1024**2} Mo). "
            "Réduisez ou compressez l'image, puis réessayez."
        )
    return images.type_image(contenu)


def ajouter_image(
    connexion: sqlite3.Connection,
    stockage: ImageStorage,
    enseignant: str,
    id_question: int,
    contenu: bytes | None,
) -> MediaRecord:
    """Ajoute ou remplace l'image de la question : tout ou rien, en base et sur disque.

    L'ancien fichier n'est supprimé qu'après le COMMIT, et seulement si plus aucune question ne
    l'utilise (quiz dupliqué). En cas d'échec, la question garde son image et le nouveau fichier,
    s'il a été écrit, est supprimé.
    """
    depot = MediaRepository(connexion)
    verifier_question(depot, enseignant, id_question)
    type_mime = controler_image(contenu)
    assert contenu is not None

    id_fichier = str(uuid4())
    orpheline: MediaRecord | None = None
    try:
        with transaction(connexion):
            ancienne = depot.media_de_question(id_question)
            media = depot.creer(id_fichier, type_mime)
            depot.associer(id_question, media.id)
            if ancienne is not None and depot.supprimer_si_orpheline(ancienne.id):
                orpheline = ancienne
            stockage.enregistrer(id_fichier, contenu)
    except BaseException as erreur:
        stockage.supprimer(id_fichier)
        if isinstance(erreur, (InternalStorageError, sqlite3.Error, OSError)):
            raise DatabaseUnavailableError() from erreur
        raise
    if orpheline is not None:
        stockage.supprimer(orpheline.uuid)
    return media


def retirer_image(
    connexion: sqlite3.Connection, stockage: ImageStorage, enseignant: str, id_question: int
) -> None:
    """La question n'a plus d'image ; le fichier est supprimé s'il n'est plus utilisé.

    Retirer l'image d'une question qui n'en a pas ne fait rien (idempotent).
    """
    depot = MediaRepository(connexion)
    verifier_question(depot, enseignant, id_question)
    orpheline: MediaRecord | None = None
    try:
        with transaction(connexion):
            media = depot.media_de_question(id_question)
            if media is not None:
                depot.dissocier(id_question)
                if depot.supprimer_si_orpheline(media.id):
                    orpheline = media
    except InternalStorageError as erreur:
        raise DatabaseUnavailableError() from erreur
    # Après le COMMIT seulement : si la base échoue, le fichier reste intact.
    if orpheline is not None:
        stockage.supprimer(orpheline.uuid)


def lire_image(
    connexion: sqlite3.Connection, stockage: ImageStorage, uuid: str
) -> tuple[MediaRecord, Path]:
    """Image et chemin de son fichier, pour la servir. 404 si l'une ou l'autre manque."""
    try:
        media = MediaRepository(connexion).par_uuid(uuid)
    except sqlite3.Error as erreur:
        raise DatabaseUnavailableError() from erreur
    if media is None:
        raise MediaNotFoundError()
    chemin = stockage.chemin(media.uuid)
    if not chemin.is_file():
        raise MediaNotFoundError()
    return media, chemin
