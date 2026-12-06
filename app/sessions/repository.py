"""SQLite persistence layer for quiz sessions, participants and answers (QM-40 socle).

CU2.2 (lancer un quiz), CU2.3 (rejoindre et répondre) and CU2.4 (piloter une question,
corriger) have no story yet: there is no HTTP route here to join a session, submit an answer,
or open/close a question. ``add_participant`` and ``enregistrer_reponse`` exist only so tests
(and, later, whichever story implements CU2.3/CU2.4) can set up a session's state; QM-40 itself
only ever reads it back through ``classement``.
"""

import secrets
import sqlite3
from dataclasses import dataclass

from app.database import inserted_id, utc_now


@dataclass(frozen=True)
class SessionRecord:
    """One run of a quiz, from launch to closing."""

    id: int
    quiz_id: int
    state: str
    derniere_question_fermee: int
    started_at: str
    ended_at: str | None


@dataclass(frozen=True)
class ParticipantRecord:
    """One student having joined a session under a pseudo."""

    id: int
    session_id: int
    pseudo: str
    jeton: str
    joined_at: str


@dataclass(frozen=True)
class ClassementLigne:
    """One scored participant, before rank is computed (ties keep insertion order)."""

    id_participant: int
    pseudo: str
    score: int


def _row_to_session(row: sqlite3.Row) -> SessionRecord:
    return SessionRecord(
        id=int(row["id"]),
        quiz_id=int(row["quiz_id"]),
        state=str(row["state"]),
        derniere_question_fermee=int(row["derniere_question_fermee"]),
        started_at=str(row["started_at"]),
        ended_at=str(row["ended_at"]) if row["ended_at"] is not None else None,
    )


def _row_to_participant(row: sqlite3.Row) -> ParticipantRecord:
    return ParticipantRecord(
        id=int(row["id"]),
        session_id=int(row["session_id"]),
        pseudo=str(row["pseudo"]),
        jeton=str(row["jeton"]),
        joined_at=str(row["joined_at"]),
    )


class SessionRepository:
    """Data access for quiz sessions, participants and answers."""

    def __init__(self, connection: sqlite3.Connection) -> None:
        self._conn = connection

    def create_session(self, quiz_id: int) -> SessionRecord:
        """Start a new session for a quiz (test/CU2.2 setup)."""
        now = utc_now()
        cursor = self._conn.execute(
            "INSERT INTO quiz_sessions (quiz_id, state, derniere_question_fermee, started_at)"
            " VALUES (?, 'EN_COURS', 0, ?)",
            (quiz_id, now),
        )
        return SessionRecord(
            id=inserted_id(cursor),
            quiz_id=quiz_id,
            state="EN_COURS",
            derniere_question_fermee=0,
            started_at=now,
            ended_at=None,
        )

    def get_session(self, session_id: int) -> SessionRecord | None:
        """Fetch a session by its primary key."""
        row = self._conn.execute(
            "SELECT id, quiz_id, state, derniere_question_fermee, started_at, ended_at"
            " FROM quiz_sessions WHERE id = ?",
            (session_id,),
        ).fetchone()
        return _row_to_session(row) if row is not None else None

    def end_session(self, session_id: int) -> None:
        """Mark a session as finished (test/CU2.4 setup)."""
        self._conn.execute(
            "UPDATE quiz_sessions SET state = 'TERMINEE', ended_at = ? WHERE id = ?",
            (utc_now(), session_id),
        )

    def close_question(self, session_id: int, position: int) -> None:
        """Freeze scores up to and including ``position`` (test/CU2.4 setup)."""
        self._conn.execute(
            "UPDATE quiz_sessions SET derniere_question_fermee = ?"
            " WHERE id = ? AND derniere_question_fermee < ?",
            (position, session_id, position),
        )

    def add_participant(self, session_id: int, pseudo: str) -> ParticipantRecord:
        """Join a session under ``pseudo`` and issue its opaque access token (test/CU2.3
        setup)."""
        now = utc_now()
        jeton = secrets.token_urlsafe(24)
        cursor = self._conn.execute(
            "INSERT INTO participants (session_id, pseudo, jeton, joined_at)"
            " VALUES (?, ?, ?, ?)",
            (session_id, pseudo, jeton, now),
        )
        return ParticipantRecord(
            id=inserted_id(cursor), session_id=session_id, pseudo=pseudo, jeton=jeton,
            joined_at=now,
        )

    def get_participant_by_token(self, jeton: str) -> ParticipantRecord | None:
        """Resolve a participant from their access token."""
        row = self._conn.execute(
            "SELECT id, session_id, pseudo, jeton, joined_at FROM participants WHERE jeton = ?",
            (jeton,),
        ).fetchone()
        return _row_to_participant(row) if row is not None else None

    def enregistrer_reponse(
        self, participant_id: int, question_id: int, est_correcte: bool, points: int
    ) -> None:
        """Record one scored answer (test/CU2.3+CU2.4 setup; flat 1-point scoring until CU1.8
        provides a real barème)."""
        self._conn.execute(
            "INSERT INTO reponses (participant_id, question_id, est_correcte, points, submitted_at)"
            " VALUES (?, ?, ?, ?, ?)",
            (participant_id, question_id, 1 if est_correcte else 0, points, utc_now()),
        )

    def classement(self, session_id: int) -> list[ClassementLigne]:
        """Participants of a session ordered by score (desc), ties broken by join order."""
        rows = self._conn.execute(
            """
            SELECT p.id, p.pseudo, COALESCE(SUM(r.points), 0) AS score
            FROM participants p
            LEFT JOIN reponses r ON r.participant_id = p.id
            WHERE p.session_id = ?
            GROUP BY p.id
            ORDER BY score DESC, p.joined_at ASC, p.id ASC
            """,
            (session_id,),
        ).fetchall()
        return [
            ClassementLigne(id_participant=int(row["id"]), pseudo=str(row["pseudo"]),
                             score=int(row["score"]))
            for row in rows
        ]
