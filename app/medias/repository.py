"""Accès SQLite aux images et à leur rattachement aux questions (QM-26)."""

import sqlite3
from dataclasses import dataclass

from app.database import inserted_id


@dataclass(frozen=True)
class MediaRecord:
    """Ligne de la table ``medias``."""

    id: int
    uuid: str
    mime_type: str


def _media(ligne: sqlite3.Row) -> MediaRecord:
    return MediaRecord(
        id=int(ligne["id"]), uuid=str(ligne["uuid"]), mime_type=str(ligne["mime_type"])
    )


class MediaRepository:
    """Requêtes sur ``medias`` et ``question_medias``."""

    def __init__(self, connexion: sqlite3.Connection) -> None:
        self._conn = connexion

    def proprietaire_question(self, id_question: int) -> str | None:
        """Propriétaire (LDAP) du cours de la question ; ``None`` si la question n'existe pas."""
        ligne = self._conn.execute(
            "SELECT c.owner_ldap FROM questions q"
            " JOIN quizzes z ON z.id = q.quiz_id"
            " JOIN courses c ON c.id = z.course_id"
            " WHERE q.id = ?",
            (id_question,),
        ).fetchone()
        return None if ligne is None else str(ligne["owner_ldap"])

    def creer(self, uuid: str, mime_type: str) -> MediaRecord:
        """Enregistre une image et renvoie sa ligne."""
        curseur = self._conn.execute(
            "INSERT INTO medias (uuid, mime_type) VALUES (?, ?)", (uuid, mime_type)
        )
        return MediaRecord(id=inserted_id(curseur), uuid=uuid, mime_type=mime_type)

    def par_uuid(self, uuid: str) -> MediaRecord | None:
        """Image désignée par l'UUID de son URL."""
        ligne = self._conn.execute(
            "SELECT id, uuid, mime_type FROM medias WHERE uuid = ?", (uuid,)
        ).fetchone()
        return None if ligne is None else _media(ligne)

    def media_de_question(self, id_question: int) -> MediaRecord | None:
        """Image actuelle de la question."""
        ligne = self._conn.execute(
            "SELECT m.id, m.uuid, m.mime_type FROM question_medias qm"
            " JOIN medias m ON m.id = qm.media_id WHERE qm.question_id = ?",
            (id_question,),
        ).fetchone()
        return None if ligne is None else _media(ligne)

    def medias_du_quiz(self, id_quiz: int) -> dict[int, MediaRecord]:
        """Image de chaque question illustrée du quiz, par identifiant de question."""
        lignes = self._conn.execute(
            "SELECT qm.question_id, m.id, m.uuid, m.mime_type FROM question_medias qm"
            " JOIN medias m ON m.id = qm.media_id"
            " JOIN questions q ON q.id = qm.question_id WHERE q.quiz_id = ?",
            (id_quiz,),
        ).fetchall()
        return {int(ligne["question_id"]): _media(ligne) for ligne in lignes}

    def medias_du_cours(self, id_cours: int) -> list[MediaRecord]:
        """Images utilisées par au moins une question d'un quiz du cours."""
        lignes = self._conn.execute(
            "SELECT DISTINCT m.id, m.uuid, m.mime_type FROM question_medias qm"
            " JOIN medias m ON m.id = qm.media_id"
            " JOIN questions q ON q.id = qm.question_id"
            " JOIN quizzes z ON z.id = q.quiz_id WHERE z.course_id = ?",
            (id_cours,),
        ).fetchall()
        return [_media(ligne) for ligne in lignes]

    def associer(self, id_question: int, id_media: int) -> None:
        """Rattache l'image à la question, en remplaçant la précédente."""
        self._conn.execute(
            "INSERT INTO question_medias (question_id, media_id) VALUES (?, ?)"
            " ON CONFLICT (question_id) DO UPDATE SET media_id = excluded.media_id",
            (id_question, id_media),
        )

    def dissocier(self, id_question: int) -> None:
        """La question n'a plus d'image."""
        self._conn.execute("DELETE FROM question_medias WHERE question_id = ?", (id_question,))

    def supprimer_si_orpheline(self, id_media: int) -> bool:
        """Supprime l'image si plus aucune question ne l'utilise ; indique si c'est fait."""
        curseur = self._conn.execute(
            "DELETE FROM medias WHERE id = ?"
            " AND NOT EXISTS (SELECT 1 FROM question_medias WHERE media_id = ?)",
            (id_media, id_media),
        )
        return curseur.rowcount == 1
