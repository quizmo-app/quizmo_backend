"""Business logic for QM-15 (CU2.2): launch, start, drive and close a live quiz session."""

import sqlite3

from app.courses.repository import CourseRepository
from app.database import transaction
from app.exceptions import (
    AccessDeniedError,
    DatabaseUnavailableError,
    InvalidQuizForInsertionError,
    NoParticipantError,
    QuestionNotClosedError,
    QuestionNotFoundError,
    SessionNotFoundError,
    SessionStateError,
)
from app.quizzes.repository import QuestionRecord, QuizRepository
from app.sessions.repository import ClassementLigne, SessionRecord, SessionRepository
from app.sessions.resultats import (
    repartition_libre,
    repartition_qcm,
    repartition_relier,
    taux_reussite,
    temps_moyen,
)
from app.sessions.schemas import (
    LigneClassementResponse,
    QuestionEnCoursResponse,
    QuestionResultatsResponse,
    RepartitionLibreResponse,
    RepartitionOptionResponse,
    RepartitionPaireResponse,
    SessionQuizResponse,
)

_CANCEL_REFUSED = (
    "Le quiz n'est plus en salle d'attente : il ne peut plus être annulé. "
    "Clôturez-le depuis la présentation."
)
_START_REFUSED = (
    "Ce quiz a déjà démarré, a été annulé ou est terminé. Relancez-le depuis la présentation."
)
_NEXT_REFUSED = (
    "Ce quiz n'est pas en cours : démarrez-le d'abord, ou relancez-le s'il est terminé."
)


def lien_rejoindre(code: str) -> str:
    """Front-end path a student opens (or scans as a QR code) to join the session."""
    return f"/rejoindre/{code}"


def classer(lignes: list[ClassementLigne]) -> list[LigneClassementResponse]:
    """Competition ranking: equal scores share a rank (1, 2, 2, 4)."""
    resultat: list[LigneClassementResponse] = []
    rang = 0
    score_precedent: int | None = None
    for index, ligne in enumerate(lignes, start=1):
        if ligne.score != score_precedent:
            rang = index
            score_precedent = ligne.score
        resultat.append(LigneClassementResponse(rang=rang, pseudo=ligne.pseudo, score=ligne.score))
    return resultat


class SessionService:
    """Quiz session lifecycle on the teacher side."""

    def __init__(self, connection: sqlite3.Connection) -> None:
        self._conn = connection
        self._courses = CourseRepository(connection)
        self._quizzes = QuizRepository(connection)
        self._sessions = SessionRepository(connection)

    def _questions(self, quiz_id: int) -> list[QuestionRecord]:
        result = self._quizzes.get_quiz(quiz_id)
        return result[1] if result is not None else []

    def _require_owned_session(self, teacher_id: str, session_id: int) -> SessionRecord:
        session = self._sessions.get_session(session_id)
        if session is None:
            raise SessionNotFoundError()
        result = self._quizzes.get_quiz(session.quiz_id)
        course = self._courses.get_course(result[0].course_id) if result is not None else None
        if course is None or course.owner_ldap != teacher_id:
            raise AccessDeniedError()
        return session

    def describe(self, session: SessionRecord) -> SessionQuizResponse:
        """Public state of ``session`` (current question while running, ranking once over)."""
        questions = self._questions(session.quiz_id)
        question_courante = None
        if session.state == "EN_COURS" and session.question_ouverte_le is not None:
            question = questions[session.question_courante - 1]
            question_courante = QuestionEnCoursResponse(
                id_question=question.id,
                ordre=question.position,
                type=question.type,
                enonce=question.statement,
                duree=question.duration,
                ouverte_le=session.question_ouverte_le,
            )
        classement = (
            classer(self._sessions.classement(session.id)) if session.state == "TERMINEE" else []
        )
        return SessionQuizResponse(
            id_session=session.id,
            id_quiz=session.quiz_id,
            code=session.code,
            lien=lien_rejoindre(session.code),
            etat=session.state,
            nb_participants=self._sessions.count_participants(session.id),
            nb_questions=len(questions),
            question_courante=question_courante,
            classement=classement,
        )

    # --- Called by the presentation, inside its own transaction -----------------------------

    def launch(self, quiz_id: int) -> SessionRecord:
        """Resume the quiz's active session (RL09) or open a new waiting room (RL01, RL10)."""
        if not self._questions(quiz_id):
            raise InvalidQuizForInsertionError(
                "Ce quiz ne contient aucune question : il ne peut pas être lancé.",
                action="Ajouter au moins une question au quiz (CU1.3)",
            )
        active = self._sessions.get_active_for_quiz(quiz_id)
        return active if active is not None else self._sessions.create_session(quiz_id)

    def close_active(self, quiz_id: int) -> None:
        """Cancel the quiz's waiting room, or finish its running session keeping results."""
        active = self._sessions.get_active_for_quiz(quiz_id)
        if active is None:
            return
        if active.state == "SALLE_ATTENTE":
            self._sessions.cancel(active.id)
        else:
            self._sessions.end_session(active.id)

    # --- Teacher routes ---------------------------------------------------------------------

    def get_state(self, teacher_id: str, session_id: int) -> SessionQuizResponse:
        """Current state of a session owned by ``teacher_id``."""
        return self.describe(self._require_owned_session(teacher_id, session_id))

    def _reread(self, session_id: int, expected_state: str, refusal: str) -> SessionRecord:
        """Re-read the session under the write lock so concurrent clicks cannot interleave."""
        session = self._sessions.get_session(session_id)
        if session is None:
            raise SessionNotFoundError()
        if session.state != expected_state:
            raise SessionStateError(refusal)
        return session

    def cancel(self, teacher_id: str, session_id: int) -> SessionQuizResponse:
        """Cancel a session still in its waiting room (RL08)."""
        self._require_owned_session(teacher_id, session_id)
        with transaction(self._conn):
            session = self._reread(session_id, "SALLE_ATTENTE", _CANCEL_REFUSED)
            self._sessions.cancel(session.id)
        return self.get_state(teacher_id, session_id)

    def start(self, teacher_id: str, session_id: int) -> SessionQuizResponse:
        """Open question 1 and start its timer once at least one student has joined (RL03)."""
        self._require_owned_session(teacher_id, session_id)
        with transaction(self._conn):
            session = self._reread(session_id, "SALLE_ATTENTE", _START_REFUSED)
            if self._sessions.count_participants(session.id) == 0:
                raise NoParticipantError()
            self._sessions.open_question(session.id, 1)
        return self.get_state(teacher_id, session_id)

    def next_question(self, teacher_id: str, session_id: int) -> SessionQuizResponse:
        """Close the current question; open the next one or finish after the last (RL14)."""
        self._require_owned_session(teacher_id, session_id)
        with transaction(self._conn):
            session = self._reread(session_id, "EN_COURS", _NEXT_REFUSED)
            if session.question_courante < len(self._questions(session.quiz_id)):
                self._sessions.open_question(session.id, session.question_courante + 1)
            else:
                self._sessions.end_session(session.id)
        return self.get_state(teacher_id, session_id)

    def get_question_resultats(
        self, teacher_id: str, session_id: int, question_id: int
    ) -> QuestionResultatsResponse:
        """Results of one closed question of this session (QM-21)."""
        session = self._require_owned_session(teacher_id, session_id)
        result = self._quizzes.get_quiz(session.quiz_id)
        assert result is not None
        quiz, questions = result
        question = next((item for item in questions if item.id == question_id), None)
        if question is None:
            raise QuestionNotFoundError()
        if question.position > session.derniere_question_fermee:
            raise QuestionNotClosedError()

        try:
            reponses = self._sessions.list_reponses_for_question(session.id, question_id)
        except sqlite3.Error as exc:
            raise DatabaseUnavailableError() from exc

        masque = quiz.mode == "SONDAGE"
        total_participants = self._sessions.count_participants(session.id)

        repartition_options = repartition_paires = repartition_libre_lignes = None
        if question.type == "QCM":
            repartition_options = repartition_qcm(question.configuration, reponses, masque)
        elif question.type == "RELIER":
            repartition_paires = repartition_relier(question.configuration, reponses)
        else:
            repartition_libre_lignes = repartition_libre(question.configuration, reponses, masque)

        return QuestionResultatsResponse(
            id_question=question.id,
            type=question.type,
            enonce=question.statement,
            nb_participants=total_participants,
            nb_reponses=len(reponses),
            taux_reussite=None if masque else taux_reussite(reponses, total_participants),
            temps_moyen=None if masque else temps_moyen(reponses),
            repartition_options=(
                [RepartitionOptionResponse(**ligne) for ligne in repartition_options]
                if repartition_options is not None
                else None
            ),
            repartition_paires=(
                [RepartitionPaireResponse(**ligne) for ligne in repartition_paires]
                if repartition_paires is not None
                else None
            ),
            repartition_libre=(
                [RepartitionLibreResponse(**ligne) for ligne in repartition_libre_lignes]
                if repartition_libre_lignes is not None
                else None
            ),
        )
