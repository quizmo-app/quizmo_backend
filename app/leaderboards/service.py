"""Business rules of CU3.1 and CU3.3: create, modify or delete a teacher's leaderboards."""

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from pydantic import ValidationError

from app.courses.repository import CourseRepository
from app.database import transaction
from app.exceptions import (
    AccessDeniedError,
    CourseLockedError,
    CourseNotFoundError,
    DatabaseUnavailableError,
    InternalStorageError,
    LeaderboardNotFoundError,
    QuizNotFoundError,
    ValidationFailedError,
)
from app.leaderboards.repository import LeaderboardRecord, LeaderboardRepository
from app.leaderboards.schemas import (
    LeaderboardCreateRequest,
    LeaderboardResponse,
    LeaderboardUpdateRequest,
    QuizLieResponse,
)
from app.presentations.repository import PresentationRepository
from app.schemas_common import detail_from_pydantic_error

MSG_INVALID = "Le leaderboard contient des erreurs"
MSG_QUIZ_NOT_OWNED = "Vous ne pouvez ajouter que vos propres quiz à un leaderboard."
MSG_LOCKED = (
    "Ce cours est en cours de présentation. "
    "Terminez la séance avant de supprimer ce leaderboard."
)


@contextmanager
def database_available() -> Iterator[None]:
    """A SQLite failure, while reading or writing, becomes a 503 BDD_INDISPONIBLE."""
    try:
        yield
    except (sqlite3.Error, InternalStorageError) as exc:
        raise DatabaseUnavailableError() from exc


class LeaderboardService:
    """Modify and delete leaderboards (the quizzes and their results are never touched)."""

    def __init__(self, connection: sqlite3.Connection) -> None:
        self._conn = connection
        self._leaderboards = LeaderboardRepository(connection)
        self._courses = CourseRepository(connection)
        self._presentations = PresentationRepository(connection)

    def _owned(self, teacher_id: str, leaderboard_id: int) -> LeaderboardRecord:
        leaderboard = self._leaderboards.get_leaderboard(leaderboard_id)
        if leaderboard is None:
            raise LeaderboardNotFoundError()
        if leaderboard.owner_ldap != teacher_id:
            raise AccessDeniedError()
        return leaderboard

    def require_owned_leaderboard(self, teacher_id: str, leaderboard_id: int) -> None:
        """Controls before the body is read: 404, then 403."""
        with database_available():
            self._owned(teacher_id, leaderboard_id)

    def update_leaderboard(
        self, teacher_id: str, leaderboard_id: int, raw_body: Any
    ) -> LeaderboardResponse:
        """Rename the leaderboard and replace its quizzes and coefficients in one transaction.

        An empty ``quizLies`` keeps the leaderboard as an empty ranking (A2).
        """
        self.require_owned_leaderboard(teacher_id, leaderboard_id)
        try:
            payload = LeaderboardUpdateRequest.model_validate(raw_body)
        except ValidationError as exc:
            details = [detail_from_pydantic_error(err) for err in exc.errors()]
            raise ValidationFailedError(details, message=MSG_INVALID) from exc
        details = payload.valider()
        if details:
            raise ValidationFailedError(details, message=MSG_INVALID)
        assert payload.nom is not None and payload.quiz_lies is not None
        links = [(lien.id_quiz, lien.coefficient) for lien in payload.quiz_lies]

        with database_available(), transaction(self._conn):
            # Read again under the write lock: the leaderboard or a quiz may have been
            # deleted in the meantime.
            self._owned(teacher_id, leaderboard_id)
            self._require_owned_quizzes(teacher_id, links)
            self._leaderboards.update_leaderboard(leaderboard_id, payload.nom.strip(), links)

        return self.get_leaderboard(teacher_id, leaderboard_id)

    def create_leaderboard(self, teacher_id: str, raw_body: Any) -> LeaderboardResponse:
        """Create a leaderboard in one of the teacher's courses, with its quizzes (CU3.1).

        The course comes from the body, so the body is validated first (400), then the course
        (404, 403) and the quizzes (404, 403). No quiz (A1) creates an empty leaderboard.
        """
        try:
            payload = LeaderboardCreateRequest.model_validate(raw_body)
        except ValidationError as exc:
            details = [detail_from_pydantic_error(err) for err in exc.errors()]
            raise ValidationFailedError(details, message=MSG_INVALID) from exc
        details = payload.valider()
        if details:
            raise ValidationFailedError(details, message=MSG_INVALID)
        assert payload.id_cours is not None and payload.nom is not None
        links = [(lien.id_quiz, lien.coefficient) for lien in payload.quiz_lies]

        with database_available(), transaction(self._conn):
            course = self._courses.get_course(payload.id_cours)
            if course is None:
                raise CourseNotFoundError()
            if course.owner_ldap != teacher_id:
                raise AccessDeniedError()
            self._require_owned_quizzes(teacher_id, links)
            leaderboard_id = self._leaderboards.create_leaderboard(
                course.id, payload.nom.strip(), links
            )

        return self.get_leaderboard(teacher_id, leaderboard_id)

    def _require_owned_quizzes(self, teacher_id: str, links: list[tuple[int, float]]) -> None:
        """Every quiz exists (404) and belongs to the teacher, in any of their courses (403)."""
        owners = self._leaderboards.quiz_owners(quiz_id for quiz_id, _ in links)
        for quiz_id, _ in links:
            if quiz_id not in owners:
                raise QuizNotFoundError()
            if owners[quiz_id] != teacher_id:
                raise AccessDeniedError(MSG_QUIZ_NOT_OWNED)

    def get_leaderboard(self, teacher_id: str, leaderboard_id: int) -> LeaderboardResponse:
        """Read a leaderboard and its quizzes."""
        with database_available():
            leaderboard = self._owned(teacher_id, leaderboard_id)
            linked = self._leaderboards.list_linked_quizzes(leaderboard_id)
        return LeaderboardResponse(
            id_leaderboard=leaderboard.id,
            id_cours=leaderboard.course_id,
            nom=leaderboard.title,
            quiz_lies=[
                QuizLieResponse(
                    id_quiz=quiz.quiz_id, titre=quiz.title, coefficient=quiz.coefficient
                )
                for quiz in linked
            ],
        )

    def delete_leaderboard(self, teacher_id: str, leaderboard_id: int) -> None:
        """Delete a leaderboard, its quiz links and its places in the course (A1).

        Removing it changes the course structure, so a course being presented is locked (409),
        as for a quiz (CU1.7).
        """
        with database_available():
            leaderboard = self._owned(teacher_id, leaderboard_id)
            self._require_not_presented(leaderboard.course_id)
        with database_available(), transaction(self._conn):
            leaderboard = self._owned(teacher_id, leaderboard_id)
            self._require_not_presented(leaderboard.course_id)
            self._leaderboards.delete_leaderboard(leaderboard_id)

    def _require_not_presented(self, course_id: int) -> None:
        if self._presentations.get_unfinished(course_id) is not None:
            raise CourseLockedError(MSG_LOCKED)
