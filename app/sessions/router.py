"""HTTP routes for quiz sessions: QM-15 (teacher side) and QM-40 (classement, student side).

A session is created by ``POST /api/cours/{id}/presentation/quiz/lancer`` (presentations).
"""

from fastapi import APIRouter

from app.dependencies import DbDep, ParticipantTokenDep, TeacherDep
from app.sessions.schemas import (
    ClassementResponse,
    QuestionResultatsResponse,
    SessionQuizResponse,
)
from app.sessions.service import SessionService

router = APIRouter(prefix="/api/sessions", tags=["sessions"])


@router.get(
    "/{id_session}", response_model=SessionQuizResponse, response_model_by_alias=True
)
def get_session(id_session: int, teacher: TeacherDep, db: DbDep) -> SessionQuizResponse:
    """Current state of the session (polled by the teacher screen)."""
    return SessionService(db).get_state(teacher, id_session)


@router.post(
    "/{id_session}/annuler", response_model=SessionQuizResponse, response_model_by_alias=True
)
def cancel_session(id_session: int, teacher: TeacherDep, db: DbDep) -> SessionQuizResponse:
    """Cancel the session while still in the waiting room."""
    return SessionService(db).cancel(teacher, id_session)


@router.post(
    "/{id_session}/demarrer", response_model=SessionQuizResponse, response_model_by_alias=True
)
def start_session(id_session: int, teacher: TeacherDep, db: DbDep) -> SessionQuizResponse:
    """Start the quiz: open question 1 and its timer."""
    return SessionService(db).start(teacher, id_session)


@router.post(
    "/{id_session}/question-suivante",
    response_model=SessionQuizResponse,
    response_model_by_alias=True,
)
def next_question(id_session: int, teacher: TeacherDep, db: DbDep) -> SessionQuizResponse:
    """Close the current question and open the next one (or finish the quiz)."""
    return SessionService(db).next_question(teacher, id_session)


@router.get(
    "/{id_session}/classement",
    response_model=ClassementResponse,
    response_model_by_alias=True,
)
def consulter_classement(
    id_session: int, jeton: ParticipantTokenDep, db: DbDep
) -> ClassementResponse:
    """Classement d'une session de quiz, du point de vue du participant authentifié."""
    return SessionService(db).consulter_classement(jeton, id_session)


@router.get(
    "/{id_session}/questions/{id_question}/resultats",
    response_model=QuestionResultatsResponse,
    response_model_by_alias=True,
)
def get_question_resultats(
    id_session: int, id_question: int, teacher: TeacherDep, db: DbDep
) -> QuestionResultatsResponse:
    """Results of one closed question: distribution, correct answer, success rate (QM-21)."""
    return SessionService(db).get_question_resultats(teacher, id_session, id_question)
