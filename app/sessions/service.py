"""Business logic for QM-15 (CU2.2): launch, start, drive and close a live quiz session,
and QM-7: start and close each question, record the students' answers."""

import sqlite3
from datetime import datetime, timezone

from app.courses.repository import CourseRepository
from app.database import transaction
from app.exceptions import (
    AccessDeniedError,
    AnswerAlreadySentError,
    AnswerTooLateError,
    InvalidChoiceError,
    InvalidQuizForInsertionError,
    NoParticipantError,
    QuestionNotFoundError,
    QuestionNotOpenError,
    SessionNotFoundError,
    SessionStateError,
)
from app.quizzes.repository import QuestionRecord, QuizRepository
from app.sessions.bareme import calculer_points, choix_valides, qcm_est_correct
from app.sessions.repository import (
    ClassementLigne,
    ParticipantRecord,
    SessionRecord,
    SessionRepository,
)
from app.sessions.schemas import (
    LigneClassementResponse,
    QuestionEnCoursResponse,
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
_QUESTION_SESSION_REFUSED = (
    "Le quiz n'est pas en cours : démarrez-le depuis la salle d'attente avant de lancer une "
    "question."
)
_QUESTION_ALREADY_PLAYED = (
    "Cette question est déjà en cours ou close : elle ne peut pas être relancée."
)
_QUESTION_OTHER_RUNNING = (
    "Une autre question est en cours : clôturez-la avant d'en démarrer une nouvelle."
)
_CLOSE_REFUSED = "Cette question n'est pas en cours : il n'y a rien à clôturer."


def etat_question(session: SessionRecord) -> str | None:
    """State of the current question (QM-7): ``EN_COURS``, ``CLOSE``, or ``None`` if none."""
    if session.state != "EN_COURS" or session.question_courante == 0:
        return None
    if session.derniere_question_fermee >= session.question_courante:
        return "CLOSE"
    return "EN_COURS"


def secondes_ecoulees(session: SessionRecord) -> float:
    """Seconds since the current question opened, measured by the server clock (RP05)."""
    assert session.question_ouverte_le is not None
    ouverte = datetime.fromisoformat(session.question_ouverte_le)
    return (datetime.now(timezone.utc) - ouverte).total_seconds()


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
                etat=etat_question(session) or "EN_COURS",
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
        """Leave the waiting room once a student has joined (RL03); no question is open yet:
        the teacher starts each one (QM-7)."""
        self._require_owned_session(teacher_id, session_id)
        with transaction(self._conn):
            session = self._reread(session_id, "SALLE_ATTENTE", _START_REFUSED)
            if self._sessions.count_participants(session.id) == 0:
                raise NoParticipantError()
            self._sessions.start(session.id)
        return self.get_state(teacher_id, session_id)

    def next_question(self, teacher_id: str, session_id: int) -> SessionQuizResponse:
        """Shortcut: close the current question if running, then open the next one, or finish
        after the last (RL14)."""
        self._require_owned_session(teacher_id, session_id)
        with transaction(self._conn):
            session = self._reread(session_id, "EN_COURS", _NEXT_REFUSED)
            if session.question_courante < len(self._questions(session.quiz_id)):
                self._sessions.open_question(session.id, session.question_courante + 1)
            else:
                self._sessions.end_session(session.id)
        return self.get_state(teacher_id, session_id)

    # --- QM-7 : piloter une question --------------------------------------------------------

    def _question_of(self, session: SessionRecord, question_id: int) -> QuestionRecord:
        question = next(
            (q for q in self._questions(session.quiz_id) if q.id == question_id), None
        )
        if question is None:
            raise QuestionNotFoundError()
        return question

    def start_question(
        self, teacher_id: str, session_id: int, question_id: int
    ) -> SessionQuizResponse:
        """Open the next question of the quiz and start its server timer (RP01, RP10)."""
        self._require_owned_session(teacher_id, session_id)
        with transaction(self._conn):
            session = self._reread(session_id, "EN_COURS", _QUESTION_SESSION_REFUSED)
            question = self._question_of(session, question_id)
            if question.position <= session.question_courante:
                raise SessionStateError(_QUESTION_ALREADY_PLAYED)
            if etat_question(session) == "EN_COURS":
                raise SessionStateError(_QUESTION_OTHER_RUNNING)
            if question.position != session.question_courante + 1:
                raise SessionStateError(
                    "Les questions se jouent dans l'ordre : "
                    f"démarrez d'abord la question {session.question_courante + 1}."
                )
            self._sessions.open_question(session.id, question.position)
        return self.get_state(teacher_id, session_id)

    def close_question(
        self, teacher_id: str, session_id: int, question_id: int
    ) -> SessionQuizResponse:
        """« Clore maintenant »: close the running question before the end of its timer (RP07)."""
        self._require_owned_session(teacher_id, session_id)
        with transaction(self._conn):
            session = self._reread(session_id, "EN_COURS", _CLOSE_REFUSED)
            question = self._question_of(session, question_id)
            if question.position != session.question_courante or etat_question(session) != (
                "EN_COURS"
            ):
                raise SessionStateError(_CLOSE_REFUSED)
            self._sessions.close_question(session.id)
        return self.get_state(teacher_id, session_id)

    def close_expired(self, session_id: int, position: int) -> bool:
        """End of the timer (RP06): close question ``position`` if it is still running."""
        with transaction(self._conn):
            session = self._sessions.get_session(session_id)
            if (
                session is None
                or session.question_courante != position
                or etat_question(session) != "EN_COURS"
            ):
                return False
            self._sessions.close_question(session.id)
        return True

    def answer(self, participant: ParticipantRecord, question_id: int, choix: list[str]) -> None:
        """Record a student's answer, scored with the server clock (RP02 to RP05, RP08)."""
        with transaction(self._conn):
            session = self._sessions.get_session(participant.session_id)
            if session is None or etat_question(session) is None:
                raise QuestionNotOpenError()
            question = self._questions(session.quiz_id)[session.question_courante - 1]
            if question.id != question_id:
                raise QuestionNotOpenError()
            ecoulees = secondes_ecoulees(session)
            if etat_question(session) == "CLOSE" or ecoulees > question.duration:
                raise AnswerTooLateError()
            if self._sessions.a_repondu(participant.id, question.id):
                raise AnswerAlreadySentError()
            if question.type != "QCM" or not choix_valides(question.configuration, choix):
                raise InvalidChoiceError()
            correcte = qcm_est_correct(question.configuration, choix)
            points = calculer_points(correcte, ecoulees, question.duration)
            self._sessions.enregistrer_reponse(participant.id, question.id, correcte, points, choix)
