"""QM-28: close a quiz session (CU2.10), whatever its state, from its access code."""

import sqlite3

from app.database import transaction
from app.exceptions import (
    DatabaseUnavailableError,
    InternalStorageError,
    SessionNotFoundError,
    SessionStateError,
)
from app.presentations.repository import PresentationRepository
from app.presentations.service import current_running_quiz_id
from app.quizzes.repository import QuizRepository
from app.sessions.repository import SessionRecord, SessionRepository
from app.sessions.schemas import SessionQuizResponse
from app.sessions.service import SessionService

FERMEES = ("TERMINEE", "ANNULEE")
MSG_DEJA_CLOTUREE = "Cette séance est déjà clôturée : elle ne peut pas être rouverte."


class ClotureSessionService:
    """Close a session: its open question is locked, its code expires, its results stay."""

    def __init__(self, connection: sqlite3.Connection) -> None:
        self._conn = connection
        self._sessions = SessionRepository(connection)
        self._service = SessionService(connection)

    def cloturer_seance(
        self, teacher_id: str, code: str
    ) -> tuple[SessionRecord, SessionQuizResponse]:
        """Close the session of ``code``; return it as it was before, and its new state.

        Controls: 404 (no session with this code), 403 (not the teacher's), then 409 (already
        closed, A2: nothing is broadcast). An open question is closed first (A1). If the course
        presentation was running this quiz, it goes back to the presentation (step 7).
        """
        try:
            trouvee = self._sessions.get_latest_by_code(code.strip().upper())
            if trouvee is None:
                raise SessionNotFoundError()
            self._service.require_owned_session(teacher_id, trouvee.id)
            with transaction(self._conn):
                avant = self._sessions.get_session(trouvee.id)
                if avant is None:
                    raise SessionNotFoundError()
                if avant.state in FERMEES:
                    raise SessionStateError(MSG_DEJA_CLOTUREE)
                self._sessions.end_session(avant.id)
                self._revenir_a_la_presentation(avant.quiz_id)
            apres = self._sessions.get_session(avant.id)
            assert apres is not None
            return avant, self._service.describe(apres)
        except (sqlite3.Error, InternalStorageError) as exc:
            raise DatabaseUnavailableError() from exc

    def _revenir_a_la_presentation(self, quiz_id: int) -> None:
        """``QUIZ_EN_COURS`` on this quiz becomes ``EN_PRESENTATION`` (as ``quiz/cloturer``)."""
        result = QuizRepository(self._conn).get_quiz(quiz_id)
        if result is None:
            return
        course_id = result[0].course_id
        if current_running_quiz_id(self._conn, course_id) != quiz_id:
            return
        presentations = PresentationRepository(self._conn)
        presentation = presentations.get_unfinished(course_id)
        assert presentation is not None
        presentations.update_state(presentation.id, "EN_PRESENTATION")
