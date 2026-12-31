"""Business logic for quiz sessions: QM-15 (CU2.2, launch, start, drive and close a live
session), QM-7 (start and close each question, record the students' answers), QM-40 (CU3.4,
a participant consults the classement) and QM-21 (results of a question)."""

import sqlite3
from datetime import datetime, timezone

from app.courses.repository import CourseRepository
from app.database import transaction
from app.exceptions import (
    AccessDeniedError,
    AnswerAlreadySentError,
    AnswerTooLateError,
    AuthenticationError,
    DatabaseUnavailableError,
    InvalidChoiceError,
    InvalidQuizForInsertionError,
    NoParticipantError,
    QuestionNotClosedError,
    QuestionNotFoundError,
    QuestionNotOpenError,
    SessionNotFoundError,
    SessionStateError,
)
from app.quizzes.repository import QuestionRecord, QuizRepository
from app.quizzes.bareme import calculer_points
from app.sessions.bareme import choix_valides, qcm_est_correct
from app.sessions.repository import (
    ClassementLigne,
    ParticipantRecord,
    SessionRecord,
    SessionRepository,
)
from app.sessions.resultats import (
    repartition_libre,
    repartition_qcm,
    repartition_relier,
    taux_reussite,
    temps_moyen,
)
from app.sessions.schemas import (
    ClassementResponse,
    LigneClassement,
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


TOP = 10


def _classer_pour(
    lignes: list[ClassementLigne], id_moi: int
) -> tuple[list[LigneClassement], LigneClassement | None]:
    """QM-40 : rang de compétition (égalité = même rang, ex. 1, 2, 2, 4) ; sépare le top 10
    de la ligne du participant courant."""
    classees: list[LigneClassement] = []
    ma_ligne: LigneClassement | None = None
    for index, ligne in enumerate(lignes):
        rang = 1 + sum(1 for autre in lignes if autre.score > ligne.score)
        entree = LigneClassement(
            rang=rang,
            pseudo=ligne.pseudo,
            score=ligne.score,
            est_moi=ligne.id_participant == id_moi,
        )
        if index < TOP:
            classees.append(entree)
        if ligne.id_participant == id_moi:
            ma_ligne = entree
    return classees, ma_ligne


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
        result = self._quizzes.get_quiz(session.quiz_id)
        questions = result[1] if result is not None else []
        sondage = result is not None and result[0].mode == "SONDAGE"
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
            classer(self._sessions.classement(session.id))
            if session.state == "TERMINEE" and not sondage  # pas de classement en Sondage (RB-14)
            else []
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

    def require_owned_session(self, teacher_id: str, session_id: int) -> SessionRecord:
        """The session exists (404) and its quiz is in one of the teacher's courses (403)."""
        return self._require_owned_session(teacher_id, session_id)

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

    # --- Student route (QM-40) --------------------------------------------------------------

    def consulter_classement(self, jeton: str, id_session: int) -> ClassementResponse:
        """Le classement vu par le participant propriétaire de ``jeton`` (RC-01 à RC-07, RC-09).

        Droits (RC-10) : jeton inconnu → 401 ; session inconnue → 404 ; jeton d'une autre
        session → 403.
        """
        moi = self._sessions.get_participant_by_token(jeton)
        if moi is None:
            raise AuthenticationError()
        session = self._sessions.get_session(id_session)
        if session is None:
            raise SessionNotFoundError()
        if moi.session_id != id_session:
            raise AccessDeniedError()

        if session.derniere_question_fermee == 0:
            # RC-02 : aucune question fermée, rien à classer.
            return ClassementResponse(
                id_session=session.id,
                etat_session=session.state,
                en_attente=True,
                top10=[],
                ma_ligne=None,
            )

        top10, ma_ligne = _classer_pour(self._sessions.classement(id_session), moi.id)
        return ClassementResponse(
            id_session=session.id,
            etat_session=session.state,
            en_attente=False,
            top10=top10,
            ma_ligne=ma_ligne,
        )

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
            quiz_et_questions = self._quizzes.get_quiz(session.quiz_id)
            if quiz_et_questions is None:
                raise QuestionNotOpenError()
            quiz, questions = quiz_et_questions
            question = questions[session.question_courante - 1]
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
            # QM-24 : points de la question et bonus du quiz ; un sondage ne rapporte rien (RB-14).
            points = (
                0
                if quiz.mode == "SONDAGE"
                else calculer_points(
                    question.points, quiz.bonus_actif, correcte, ecoulees, question.duration
                )
            )
            self._sessions.enregistrer_reponse(
                participant.id, question.id, correcte, points, choix, secondes_ecoulees=ecoulees
            )
