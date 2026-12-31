"""SQLite persistence layer for leaderboards, their quizzes and their display (CU3.2, CU3.3)."""

import json
import sqlite3
from collections.abc import Iterable
from dataclasses import dataclass

from app.database import inserted_id


@dataclass(frozen=True)
class LeaderboardRecord:
    """Stored leaderboard row, with the owner of its course."""

    id: int
    course_id: int
    title: str
    owner_ldap: str


@dataclass(frozen=True)
class LinkedQuizRecord:
    """A quiz aggregated by a leaderboard, with its coefficient."""

    quiz_id: int
    title: str
    coefficient: float


class LeaderboardRepository:
    """Data access for leaderboards and their quiz links."""

    def __init__(self, connection: sqlite3.Connection) -> None:
        self._conn = connection

    def get_leaderboard(self, leaderboard_id: int) -> LeaderboardRecord | None:
        """Read one leaderboard and the owner of its course."""
        row = self._conn.execute(
            "SELECT l.id, l.course_id, l.title, c.owner_ldap"
            " FROM leaderboards l JOIN courses c ON c.id = l.course_id WHERE l.id = ?",
            (leaderboard_id,),
        ).fetchone()
        if row is None:
            return None
        return LeaderboardRecord(
            id=int(row["id"]),
            course_id=int(row["course_id"]),
            title=str(row["title"]),
            owner_ldap=str(row["owner_ldap"]),
        )

    def list_linked_quizzes(self, leaderboard_id: int) -> list[LinkedQuizRecord]:
        """Quizzes aggregated by a leaderboard, in quiz id order."""
        rows = self._conn.execute(
            "SELECT q.id, q.title, lq.coefficient FROM leaderboard_quizzes lq"
            " JOIN quizzes q ON q.id = lq.quiz_id WHERE lq.leaderboard_id = ? ORDER BY q.id",
            (leaderboard_id,),
        ).fetchall()
        return [
            LinkedQuizRecord(
                quiz_id=int(row["id"]),
                title=str(row["title"]),
                coefficient=float(row["coefficient"]),
            )
            for row in rows
        ]

    def quiz_owners(self, quiz_ids: Iterable[int]) -> dict[int, str]:
        """Owner of the course of each existing quiz among ``quiz_ids``."""
        ids = list(quiz_ids)
        if not ids:
            return {}
        placeholders = ", ".join("?" for _ in ids)
        rows = self._conn.execute(
            "SELECT q.id, c.owner_ldap FROM quizzes q JOIN courses c ON c.id = q.course_id"
            f" WHERE q.id IN ({placeholders})",
            ids,
        ).fetchall()
        return {int(row["id"]): str(row["owner_ldap"]) for row in rows}

    def update_leaderboard(
        self, leaderboard_id: int, title: str, links: list[tuple[int, float]]
    ) -> None:
        """Rename a leaderboard and replace its ``(quiz_id, coefficient)`` links."""
        self._conn.execute(
            "UPDATE leaderboards SET title = ? WHERE id = ?", (title, leaderboard_id)
        )
        self._conn.execute(
            "DELETE FROM leaderboard_quizzes WHERE leaderboard_id = ?", (leaderboard_id,)
        )
        self._insert_links(leaderboard_id, links)

    def create_leaderboard(
        self, course_id: int, title: str, links: list[tuple[int, float]]
    ) -> int:
        """Insert a leaderboard of a course with its ``(quiz_id, coefficient)`` links."""
        cursor = self._conn.execute(
            "INSERT INTO leaderboards (course_id, title) VALUES (?, ?)", (course_id, title)
        )
        leaderboard_id = inserted_id(cursor)
        self._insert_links(leaderboard_id, links)
        return leaderboard_id

    def _insert_links(self, leaderboard_id: int, links: list[tuple[int, float]]) -> None:
        self._conn.executemany(
            "INSERT INTO leaderboard_quizzes (leaderboard_id, quiz_id, coefficient)"
            " VALUES (?, ?, ?)",
            [(leaderboard_id, quiz_id, coefficient) for quiz_id, coefficient in links],
        )

    def delete_leaderboard(self, leaderboard_id: int) -> None:
        """Delete a leaderboard; ON DELETE CASCADE removes its quiz links and its insertions
        in the course versions. The quizzes and their results stay."""
        self._conn.execute("DELETE FROM leaderboards WHERE id = ?", (leaderboard_id,))

    def counted_sessions(self, leaderboard_id: int) -> list[tuple[int, float]]:
        """``(session_id, coefficient)`` of each linked quiz that counts in the ranking (CU3.2).

        For each linked quiz, its latest session not cancelled with at least one closed question
        (as in QM-40). A Sondage quiz has no points (QM-24 RB-14), so it never counts.
        """
        rows = self._conn.execute(
            """
            SELECT lq.coefficient,
                   (SELECT s.id FROM quiz_sessions s
                    WHERE s.quiz_id = lq.quiz_id AND s.state <> 'ANNULEE'
                      AND s.derniere_question_fermee > 0
                    ORDER BY s.id DESC LIMIT 1) AS session_id
            FROM leaderboard_quizzes lq JOIN quizzes q ON q.id = lq.quiz_id
            WHERE lq.leaderboard_id = ? AND q.mode <> 'SONDAGE'
            ORDER BY lq.quiz_id
            """,
            (leaderboard_id,),
        ).fetchall()
        return [
            (int(row["session_id"]), float(row["coefficient"]))
            for row in rows
            if row["session_id"] is not None
        ]

    def is_linked_quiz(self, leaderboard_id: int, quiz_id: int) -> bool:
        """The quiz is one of those the leaderboard aggregates."""
        row = self._conn.execute(
            "SELECT 1 FROM leaderboard_quizzes WHERE leaderboard_id = ? AND quiz_id = ?",
            (leaderboard_id, quiz_id),
        ).fetchone()
        return row is not None

    def get_affichage(
        self, leaderboard_id: int
    ) -> tuple[dict[str, list[int]], dict[str, int] | None, str] | None:
        """Last displayed ranking ``{pseudo: [rang, score]}``, the one before ``{pseudo: rang}``
        (``None`` before the first change) and the time of the last change."""
        row = self._conn.execute(
            "SELECT classement, rangs_precedents, date_maj FROM leaderboard_affichages"
            " WHERE leaderboard_id = ?",
            (leaderboard_id,),
        ).fetchone()
        if row is None:
            return None
        precedents = row["rangs_precedents"]
        return (
            json.loads(row["classement"]),
            json.loads(precedents) if precedents is not None else None,
            str(row["date_maj"]),
        )

    def save_affichage(
        self,
        leaderboard_id: int,
        classement: dict[str, list[int]],
        precedents: dict[str, int] | None,
        date_maj: str,
    ) -> None:
        """Store the ranking just computed and the one it replaces."""
        self._conn.execute(
            "INSERT INTO leaderboard_affichages"
            " (leaderboard_id, classement, rangs_precedents, date_maj) VALUES (?, ?, ?, ?)"
            " ON CONFLICT (leaderboard_id) DO UPDATE SET classement = excluded.classement,"
            " rangs_precedents = excluded.rangs_precedents, date_maj = excluded.date_maj",
            (
                leaderboard_id,
                json.dumps(classement, ensure_ascii=False),
                json.dumps(precedents, ensure_ascii=False) if precedents is not None else None,
                date_maj,
            ),
        )
