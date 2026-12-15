"""SQLite persistence layer for courses, versions, insertions and leaderboards."""

import json
import sqlite3
from collections.abc import Sequence

from app.courses.records import CourseRecord, InsertionRecord, VersionRecord
from app.database import inserted_id, utc_now


def _row_to_course(row: sqlite3.Row) -> CourseRecord:
    return CourseRecord(
        id=int(row["id"]),
        title=str(row["title"]),
        owner_ldap=str(row["owner_ldap"]),
        is_archived=bool(row["is_archived"]),
        created_at=str(row["created_at"]),
    )


_VERSION_COLUMNS = (
    "id, course_id, version_number, page_count, is_active, page_fingerprints,"
    " origin, source_version_id, pdf_version_number, created_at"
)


def _row_to_version(row: sqlite3.Row) -> VersionRecord:
    fingerprints = tuple(json.loads(str(row["page_fingerprints"])))
    source_version_id = row["source_version_id"]
    return VersionRecord(
        id=int(row["id"]),
        course_id=int(row["course_id"]),
        version_number=int(row["version_number"]),
        page_count=int(row["page_count"]),
        is_active=bool(row["is_active"]),
        page_fingerprints=fingerprints,
        origin=str(row["origin"]),
        source_version_id=int(source_version_id) if source_version_id is not None else None,
        pdf_version_number=int(row["pdf_version_number"]),
        created_at=str(row["created_at"]),
    )


def _row_to_insertion(row: sqlite3.Row) -> InsertionRecord:
    item_type = str(row["type_element"])
    item_id = int(row["id_quiz"]) if item_type == "QUIZ" else int(row["id_leaderboard"])
    return InsertionRecord(
        id=int(row["id"]),
        course_id=int(row["course_id"]),
        version_id=int(row["id_version"]),
        item_type=item_type,
        item_id=item_id,
        title=str(row["title"]),
        after_page=int(row["apres_page"]),
        ordre=int(row["ordre"]),
        page_fingerprint=str(row["empreinte"]),
    )


class CourseRepository:  # pylint: disable=too-many-public-methods
    """Data access for courses, versions, insertions and leaderboards."""

    def __init__(self, connection: sqlite3.Connection) -> None:
        self._conn = connection

    def get_course(self, course_id: int) -> CourseRecord | None:
        """Fetch a course by primary key."""
        row = self._conn.execute(
            "SELECT id, title, owner_ldap, is_archived, created_at FROM courses WHERE id = ?",
            (course_id,),
        ).fetchone()
        return _row_to_course(row) if row is not None else None

    def list_courses_for_owner(self, owner_ldap: str) -> list[CourseRecord]:
        """List the courses of one teacher, oldest first."""
        rows = self._conn.execute(
            "SELECT id, title, owner_ldap, is_archived, created_at FROM courses"
            " WHERE owner_ldap = ? ORDER BY id",
            (owner_ldap,),
        ).fetchall()
        return [_row_to_course(row) for row in rows]

    def count_quizzes(self, course_id: int) -> int:
        """Number of quizzes attached to a course."""
        row = self._conn.execute(
            "SELECT COUNT(*) AS total FROM quizzes WHERE course_id = ?", (course_id,)
        ).fetchone()
        return int(row["total"])

    def get_active_version(self, course_id: int) -> VersionRecord | None:
        """Fetch the active version of a course."""
        row = self._conn.execute(
            f"SELECT {_VERSION_COLUMNS} FROM course_versions WHERE course_id = ? AND is_active = 1",
            (course_id,),
        ).fetchone()
        return _row_to_version(row) if row is not None else None

    def get_version_by_id(self, version_id: int) -> VersionRecord | None:
        """Fetch a course version by its primary key."""
        row = self._conn.execute(
            f"SELECT {_VERSION_COLUMNS} FROM course_versions WHERE id = ?",
            (version_id,),
        ).fetchone()
        return _row_to_version(row) if row is not None else None

    def get_version_by_number(self, course_id: int, version_number: int) -> VersionRecord | None:
        """Fetch a specific version number of a course."""
        row = self._conn.execute(
            f"SELECT {_VERSION_COLUMNS} FROM course_versions"
            " WHERE course_id = ? AND version_number = ?",
            (course_id, version_number),
        ).fetchone()
        return _row_to_version(row) if row is not None else None

    def get_oldest_version(self, course_id: int) -> VersionRecord | None:
        """Fetch the version with the lowest version number (candidate for purge)."""
        row = self._conn.execute(
            f"SELECT {_VERSION_COLUMNS} FROM course_versions"
            " WHERE course_id = ? ORDER BY version_number ASC LIMIT 1",
            (course_id,),
        ).fetchone()
        return _row_to_version(row) if row is not None else None

    def count_versions(self, course_id: int) -> int:
        """Number of versions (active and archived) kept for a course."""
        row = self._conn.execute(
            "SELECT COUNT(*) AS total FROM course_versions WHERE course_id = ?", (course_id,)
        ).fetchone()
        return int(row["total"])

    def count_versions_using_pdf(self, course_id: int, pdf_version_number: int) -> int:
        """How many versions still read the ``v{pdf_version_number}.pdf`` file."""
        row = self._conn.execute(
            "SELECT COUNT(*) AS total FROM course_versions"
            " WHERE course_id = ? AND pdf_version_number = ?",
            (course_id, pdf_version_number),
        ).fetchone()
        return int(row["total"])

    def list_versions_for_course(self, course_id: int) -> list[VersionRecord]:
        """List all kept versions of a course, newest first."""
        rows = self._conn.execute(
            f"SELECT {_VERSION_COLUMNS} FROM course_versions"
            " WHERE course_id = ? ORDER BY version_number DESC",
            (course_id,),
        ).fetchall()
        return [_row_to_version(row) for row in rows]

    def count_quiz_insertions_by_version(self, course_id: int) -> dict[int, int]:
        """Number of quiz insertions placed on each version of a course."""
        rows = self._conn.execute(
            "SELECT id_version, COUNT(*) AS total FROM insertions"
            " WHERE course_id = ? AND type_element = 'QUIZ' GROUP BY id_version",
            (course_id,),
        ).fetchall()
        return {int(row["id_version"]): int(row["total"]) for row in rows}

    def list_insertions_for_version(self, version_id: int) -> list[InsertionRecord]:
        """List quiz and leaderboard insertions on a version in page/ordre order."""
        rows = self._conn.execute(
            """
            SELECT
                i.id, i.course_id, i.id_version, i.type_element, i.id_quiz, i.id_leaderboard,
                i.apres_page, i.ordre, i.empreinte,
                COALESCE(q.title, l.title, '') AS title
            FROM insertions i
            LEFT JOIN quizzes q ON q.id = i.id_quiz
            LEFT JOIN leaderboards l ON l.id = i.id_leaderboard
            WHERE i.id_version = ?
            ORDER BY i.apres_page ASC, i.ordre ASC, i.id ASC
            """,
            (version_id,),
        ).fetchall()
        return [_row_to_insertion(row) for row in rows]

    def create_course_with_v1(
        self, title: str, owner_ldap: str, page_count: int, fingerprints: Sequence[str]
    ) -> tuple[CourseRecord, VersionRecord]:
        """Insert a new course and its active version 1."""
        now = utc_now()
        cursor = self._conn.execute(
            "INSERT INTO courses (title, owner_ldap, is_archived, created_at) VALUES (?, ?, 0, ?)",
            (title, owner_ldap, now),
        )
        course_id = inserted_id(cursor)
        version_cursor = self._conn.execute(
            "INSERT INTO course_versions"
            " (course_id, version_number, page_count, is_active, page_fingerprints, created_at,"
            " origin, source_version_id, pdf_version_number)"
            " VALUES (?, 1, ?, 1, ?, ?, 'IMPORT', NULL, 1)",
            (course_id, page_count, json.dumps(list(fingerprints)), now),
        )
        version_id = inserted_id(version_cursor)
        course = CourseRecord(
            id=course_id, title=title, owner_ldap=owner_ldap, is_archived=False, created_at=now
        )
        version = VersionRecord(
            id=version_id,
            course_id=course_id,
            version_number=1,
            page_count=page_count,
            is_active=True,
            page_fingerprints=tuple(fingerprints),
            origin="IMPORT",
            source_version_id=None,
            pdf_version_number=1,
            created_at=now,
        )
        return course, version

    def create_next_version(
        self,
        course_id: int,
        previous_version: VersionRecord,
        page_count: int,
        fingerprints: Sequence[str],
    ) -> VersionRecord:
        """Archive the previous active version and insert version k+1."""
        now = utc_now()
        next_number = previous_version.version_number + 1
        self._conn.execute(
            "UPDATE course_versions SET is_active = 0 WHERE id = ?", (previous_version.id,)
        )
        cursor = self._conn.execute(
            "INSERT INTO course_versions"
            " (course_id, version_number, page_count, is_active, page_fingerprints, created_at,"
            " origin, source_version_id, pdf_version_number)"
            " VALUES (?, ?, ?, 1, ?, ?, 'IMPORT', NULL, ?)",
            (course_id, next_number, page_count, json.dumps(list(fingerprints)), now, next_number),
        )
        version_id = inserted_id(cursor)
        return VersionRecord(
            id=version_id,
            course_id=course_id,
            version_number=next_number,
            page_count=page_count,
            is_active=True,
            page_fingerprints=tuple(fingerprints),
            origin="IMPORT",
            source_version_id=None,
            pdf_version_number=next_number,
            created_at=now,
        )

    def create_restored_version(
        self, course_id: int, previous_version: VersionRecord, source: VersionRecord
    ) -> VersionRecord:
        """Archive the active version and insert a copy of ``source`` as the new active one.

        No PDF file is written: the new version reads ``source``'s file (``pdf_version_number``
        carried over), which is why a purge only deletes a file once nothing points to it
        anymore (see ``count_versions_using_pdf``).
        """
        now = utc_now()
        next_number = previous_version.version_number + 1
        self._conn.execute(
            "UPDATE course_versions SET is_active = 0 WHERE id = ?", (previous_version.id,)
        )
        cursor = self._conn.execute(
            "INSERT INTO course_versions"
            " (course_id, version_number, page_count, is_active, page_fingerprints, created_at,"
            " origin, source_version_id, pdf_version_number)"
            " VALUES (?, ?, ?, 1, ?, ?, 'RESTAURATION', ?, ?)",
            (
                course_id,
                next_number,
                source.page_count,
                json.dumps(list(source.page_fingerprints)),
                now,
                source.id,
                source.pdf_version_number,
            ),
        )
        version_id = inserted_id(cursor)
        return VersionRecord(
            id=version_id,
            course_id=course_id,
            version_number=next_number,
            page_count=source.page_count,
            is_active=True,
            page_fingerprints=source.page_fingerprints,
            origin="RESTAURATION",
            source_version_id=source.id,
            pdf_version_number=source.pdf_version_number,
            created_at=now,
        )

    def delete_version(self, version_id: int) -> None:
        """Delete one version; ON DELETE CASCADE removes only its own insertions (never the
        quizzes or leaderboards themselves, which belong to the course)."""
        self._conn.execute("DELETE FROM course_versions WHERE id = ?", (version_id,))

    def set_course_archived(self, course_id: int, is_archived: bool) -> None:
        """Set or clear the archived flag on a course."""
        self._conn.execute(
            "UPDATE courses SET is_archived = ? WHERE id = ?",
            (1 if is_archived else 0, course_id),
        )

    def add_insertion(
        self,
        course_id: int,
        version_id: int,
        item_type: str,
        item_id: int,
        after_page: int,
        page_fingerprint: str,
    ) -> tuple[int, int]:
        """Insert a quiz or leaderboard placement, computing next ``ordre`` atomically."""
        quiz_id = item_id if item_type == "QUIZ" else None
        leaderboard_id = item_id if item_type == "LEADERBOARD" else None
        row = self._conn.execute(
            "SELECT COALESCE(MAX(ordre), 0) AS max_ordre"
            " FROM insertions WHERE id_version = ? AND apres_page = ?",
            (version_id, after_page),
        ).fetchone()
        ordre = (int(row["max_ordre"]) if row is not None else 0) + 1
        cursor = self._conn.execute(
            "INSERT INTO insertions"
            " (course_id, id_version, type_element, id_quiz, id_leaderboard,"
            " apres_page, ordre, empreinte)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (
                course_id,
                version_id,
                item_type,
                quiz_id,
                leaderboard_id,
                after_page,
                ordre,
                page_fingerprint,
            ),
        )
        return inserted_id(cursor), ordre

    def add_insertion_after(
        self, previous: InsertionRecord, item_type: str, item_id: int
    ) -> tuple[int, int]:
        """Insert right after ``previous`` on the same page; the items after it move down one rank.

        The shift goes through negative values: a single ``ordre = ordre + 1`` could briefly
        collide with ``UNIQUE (id_version, apres_page, ordre)``, checked row by row by SQLite.
        """
        self._conn.execute(
            "UPDATE insertions SET ordre = -(ordre + 1)"
            " WHERE id_version = ? AND apres_page = ? AND ordre > ?",
            (previous.version_id, previous.after_page, previous.ordre),
        )
        self._conn.execute(
            "UPDATE insertions SET ordre = -ordre"
            " WHERE id_version = ? AND apres_page = ? AND ordre < 0",
            (previous.version_id, previous.after_page),
        )
        ordre = previous.ordre + 1
        cursor = self._conn.execute(
            "INSERT INTO insertions"
            " (course_id, id_version, type_element, id_quiz, id_leaderboard,"
            " apres_page, ordre, empreinte)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (
                previous.course_id,
                previous.version_id,
                item_type,
                item_id if item_type == "QUIZ" else None,
                item_id if item_type == "LEADERBOARD" else None,
                previous.after_page,
                ordre,
                previous.page_fingerprint,
            ),
        )
        return inserted_id(cursor), ordre

    def move_insertion(
        self, insertion_id: int, version_id: int, after_page: int, page_fingerprint: str
    ) -> None:
        """Move an insertion after another page of its version, last in that page's ``ordre``."""
        row = self._conn.execute(
            "SELECT COALESCE(MAX(ordre), 0) AS max_ordre"
            " FROM insertions WHERE id_version = ? AND apres_page = ?",
            (version_id, after_page),
        ).fetchone()
        self._conn.execute(
            "UPDATE insertions SET apres_page = ?, ordre = ?, empreinte = ? WHERE id = ?",
            (after_page, int(row["max_ordre"]) + 1, page_fingerprint, insertion_id),
        )

    def reorder_page(self, version_id: int, after_page: int, insertion_ids: Sequence[int]) -> None:
        """Renumber ``ordre`` 1..n on one page, following ``insertion_ids`` (all the page's items).

        Goes through negative values, like ``add_insertion_after``, so that
        ``UNIQUE (id_version, apres_page, ordre)`` never sees two rows with the same rank.
        """
        for rank, insertion_id in enumerate(insertion_ids, start=1):
            self._conn.execute(
                "UPDATE insertions SET ordre = ?"
                " WHERE id = ? AND id_version = ? AND apres_page = ?",
                (-rank, insertion_id, version_id, after_page),
            )
        self._conn.execute(
            "UPDATE insertions SET ordre = -ordre"
            " WHERE id_version = ? AND apres_page = ? AND ordre < 0",
            (version_id, after_page),
        )

    def delete_insertion(self, insertion_id: int) -> None:
        """Delete one placement; the quiz or leaderboard it placed stays in the course."""
        self._conn.execute("DELETE FROM insertions WHERE id = ?", (insertion_id,))

    def delete_course(self, course_id: int) -> None:
        """Delete a course; ON DELETE CASCADE removes its versions, quizzes, questions,
        leaderboards, insertions and presentations."""
        self._conn.execute("DELETE FROM courses WHERE id = ?", (course_id,))

    def create_leaderboard(self, course_id: int, title: str) -> int:
        """Insert a new leaderboard record and return its primary key."""
        cursor = self._conn.execute(
            "INSERT INTO leaderboards (course_id, title) VALUES (?, ?)",
            (course_id, title),
        )
        return inserted_id(cursor)
