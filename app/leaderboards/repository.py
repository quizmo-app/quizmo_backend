"""SQLite persistence layer for leaderboards and the quizzes they aggregate (CU3.3)."""

import sqlite3
from collections.abc import Iterable
from dataclasses import dataclass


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
        self._conn.executemany(
            "INSERT INTO leaderboard_quizzes (leaderboard_id, quiz_id, coefficient)"
            " VALUES (?, ?, ?)",
            [(leaderboard_id, quiz_id, coefficient) for quiz_id, coefficient in links],
        )

    def delete_leaderboard(self, leaderboard_id: int) -> None:
        """Delete a leaderboard; ON DELETE CASCADE removes its quiz links and its insertions
        in the course versions. The quizzes and their results stay."""
        self._conn.execute("DELETE FROM leaderboards WHERE id = ?", (leaderboard_id,))
