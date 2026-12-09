"""SQLite persistence layer for quiz sessions, participants and answers.

Tables and ``add_participant`` / ``enregistrer_reponse`` / ``classement`` come from QM-40
(``feature/qm-40-consulter-classement``). QM-15 (CU2.2, launch a quiz) adds the access code,
the waiting room, cancellation and the current question. QM-7 adds closing a question and the
students' answers (sent over the session WebSocket). Joining a session (CU2.3) still has no HTTP
route: ``add_participant`` only lets tests set up state.

Write methods must run inside the caller's ``transaction()`` block.
"""

import json
import secrets
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone

from app.database import inserted_id, utc_now

CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # no 0/O, 1/I: read aloud or typed
CODE_LENGTH = 6
ACTIVE_STATES = ("SALLE_ATTENTE", "EN_COURS")

_SESSION_COLUMNS = (
    "id, quiz_id, code, state, question_courante, question_ouverte_le,"
    " derniere_question_fermee, started_at, ended_at"
)


@dataclass(frozen=True)
class SessionRecord:
    """One run of a quiz, from launch to closing."""

    id: int
    quiz_id: int
    code: str
    state: str
    question_courante: int
    question_ouverte_le: str | None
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


@dataclass(frozen=True)
class ReponseRecord:
    """One participant's answer to one question of a session (QM-7)."""

    participant_id: int
    est_correcte: bool
    points: int
    choix: list[str]


def horodatage_precis() -> str:
    """Current UTC time to the microsecond: the server timer of a question (QM-7 RP05)."""
    return datetime.now(timezone.utc).isoformat()


def generer_code() -> str:
    """Random 6-character access code."""
    return "".join(secrets.choice(CODE_ALPHABET) for _ in range(CODE_LENGTH))


def _row_to_session(row: sqlite3.Row) -> SessionRecord:
    return SessionRecord(
        id=int(row["id"]),
        quiz_id=int(row["quiz_id"]),
        code=str(row["code"]),
        state=str(row["state"]),
        question_courante=int(row["question_courante"]),
        question_ouverte_le=(
            str(row["question_ouverte_le"]) if row["question_ouverte_le"] is not None else None
        ),
        derniere_question_fermee=int(row["derniere_question_fermee"]),
        started_at=str(row["started_at"]),
        ended_at=str(row["ended_at"]) if row["ended_at"] is not None else None,
    )


class SessionRepository:
    """Data access for quiz sessions, participants and answers."""

    def __init__(self, connection: sqlite3.Connection) -> None:
        self._conn = connection

    def create_session(self, quiz_id: int) -> SessionRecord:
        """Open a waiting room for ``quiz_id`` with a code unused by any active session."""
        code = generer_code()
        while self.get_active_by_code(code) is not None:
            code = generer_code()
        cursor = self._conn.execute(
            "INSERT INTO quiz_sessions (quiz_id, code, state, started_at)"
            " VALUES (?, ?, 'SALLE_ATTENTE', ?)",
            (quiz_id, code, utc_now()),
        )
        session = self.get_session(inserted_id(cursor))
        assert session is not None
        return session

    def get_session(self, session_id: int) -> SessionRecord | None:
        """Fetch a session by its primary key."""
        row = self._conn.execute(
            f"SELECT {_SESSION_COLUMNS} FROM quiz_sessions WHERE id = ?", (session_id,)
        ).fetchone()
        return _row_to_session(row) if row is not None else None

    def get_active_for_quiz(self, quiz_id: int) -> SessionRecord | None:
        """The quiz's session in waiting room or running, if any (at most one)."""
        row = self._conn.execute(
            f"SELECT {_SESSION_COLUMNS} FROM quiz_sessions"
            " WHERE quiz_id = ? AND state IN ('SALLE_ATTENTE', 'EN_COURS')",
            (quiz_id,),
        ).fetchone()
        return _row_to_session(row) if row is not None else None

    def get_active_by_code(self, code: str) -> SessionRecord | None:
        """The active session using ``code``; a cancelled or finished one no longer matches."""
        row = self._conn.execute(
            f"SELECT {_SESSION_COLUMNS} FROM quiz_sessions"
            " WHERE code = ? AND state IN ('SALLE_ATTENTE', 'EN_COURS')",
            (code,),
        ).fetchone()
        return _row_to_session(row) if row is not None else None

    def count_participants(self, session_id: int) -> int:
        """Number of students in the session."""
        row = self._conn.execute(
            "SELECT COUNT(*) AS n FROM participants WHERE session_id = ?", (session_id,)
        ).fetchone()
        return int(row["n"])

    def start(self, session_id: int) -> None:
        """Leave the waiting room; questions are then opened one by one (QM-7)."""
        self._conn.execute(
            "UPDATE quiz_sessions SET state = 'EN_COURS' WHERE id = ?", (session_id,)
        )

    def open_question(self, session_id: int, position: int) -> None:
        """Close the current question, open ``position`` and start its timer."""
        self._conn.execute(
            "UPDATE quiz_sessions SET state = 'EN_COURS',"
            " derniere_question_fermee = question_courante,"
            " question_courante = ?, question_ouverte_le = ? WHERE id = ?",
            (position, horodatage_precis(), session_id),
        )

    def close_question(self, session_id: int) -> None:
        """Close the current question; its opening time is kept to describe it (QM-7)."""
        self._conn.execute(
            "UPDATE quiz_sessions SET derniere_question_fermee = question_courante WHERE id = ?",
            (session_id,),
        )

    def cancel(self, session_id: int) -> None:
        """Cancel a session: its code can no longer be used."""
        self._conn.execute(
            "UPDATE quiz_sessions SET state = 'ANNULEE', ended_at = ? WHERE id = ?",
            (utc_now(), session_id),
        )

    def end_session(self, session_id: int) -> None:
        """Close the current question and finish the session (its results are kept)."""
        self._conn.execute(
            "UPDATE quiz_sessions SET state = 'TERMINEE',"
            " derniere_question_fermee = question_courante,"
            " question_ouverte_le = NULL, ended_at = ? WHERE id = ?",
            (utc_now(), session_id),
        )

    def add_participant(self, session_id: int, pseudo: str) -> ParticipantRecord:
        """Join a session under ``pseudo`` and issue its opaque access token (CU2.3 setup)."""
        now = utc_now()
        jeton = secrets.token_urlsafe(24)
        cursor = self._conn.execute(
            "INSERT INTO participants (session_id, pseudo, jeton, joined_at)"
            " VALUES (?, ?, ?, ?)",
            (session_id, pseudo, jeton, now),
        )
        return ParticipantRecord(
            id=inserted_id(cursor),
            session_id=session_id,
            pseudo=pseudo,
            jeton=jeton,
            joined_at=now,
        )

    def get_participant_by_jeton(self, jeton: str) -> ParticipantRecord | None:
        """The student holding ``jeton`` (QM-7: identifies a student's WebSocket)."""
        row = self._conn.execute(
            "SELECT id, session_id, pseudo, jeton, joined_at FROM participants WHERE jeton = ?",
            (jeton,),
        ).fetchone()
        if row is None:
            return None
        return ParticipantRecord(
            id=int(row["id"]),
            session_id=int(row["session_id"]),
            pseudo=str(row["pseudo"]),
            jeton=str(row["jeton"]),
            joined_at=str(row["joined_at"]),
        )

    def enregistrer_reponse(
        self,
        participant_id: int,
        question_id: int,
        est_correcte: bool,
        points: int,
        choix: list[str] | None = None,
    ) -> None:
        """Record one scored answer (points from ``bareme``; ``choix`` since QM-7)."""
        self._conn.execute(
            "INSERT INTO reponses"
            " (participant_id, question_id, est_correcte, points, choix, submitted_at)"
            " VALUES (?, ?, ?, ?, ?, ?)",
            (
                participant_id,
                question_id,
                1 if est_correcte else 0,
                points,
                json.dumps(choix) if choix is not None else None,
                utc_now(),
            ),
        )

    def a_repondu(self, participant_id: int, question_id: int) -> bool:
        """Whether the participant already answered the question (QM-7 RP03)."""
        row = self._conn.execute(
            "SELECT 1 FROM reponses WHERE participant_id = ? AND question_id = ?",
            (participant_id, question_id),
        ).fetchone()
        return row is not None

    def reponses_question(self, session_id: int, question_id: int) -> list[ReponseRecord]:
        """Answers given to ``question_id`` by the participants of ``session_id``."""
        rows = self._conn.execute(
            "SELECT r.participant_id, r.est_correcte, r.points, r.choix FROM reponses r"
            " JOIN participants p ON p.id = r.participant_id"
            " WHERE p.session_id = ? AND r.question_id = ?",
            (session_id, question_id),
        ).fetchall()
        return [
            ReponseRecord(
                participant_id=int(row["participant_id"]),
                est_correcte=bool(row["est_correcte"]),
                points=int(row["points"]),
                choix=json.loads(row["choix"]) if row["choix"] is not None else [],
            )
            for row in rows
        ]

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
            ClassementLigne(
                id_participant=int(row["id"]), pseudo=str(row["pseudo"]), score=int(row["score"])
            )
            for row in rows
        ]
