"""HTTP routes for quiz sessions: QM-15 (teacher side), QM-28 (closing), QM-40 (classement,
student side), QM-21 (results of a question) and the QM-7 live WebSocket.

A session is created by ``POST /api/cours/{id}/presentation/quiz/lancer`` (presentations).
The routes that open or close a question are ``async``: they publish the live events.
"""

import json
import sqlite3
from typing import Annotated

from fastapi import APIRouter, Depends, WebSocket, WebSocketDisconnect
from fastapi.requests import HTTPConnection
from pydantic import ValidationError

from app.config import Settings
from app.database import connect
from app.dependencies import (
    DbDep,
    ParticipantTokenDep,
    SettingsDep,
    TeacherDep,
    get_current_teacher,
)
from app.exceptions import AccessDeniedError, AppError, SessionNotFoundError
from app.sessions.cloture import ClotureSessionService
from app.sessions.direct import Diffuseur, compteur, message, question_debut
from app.sessions.repository import ParticipantRecord, SessionRecord, SessionRepository
from app.sessions.schemas import (
    AccuseReception,
    ClassementResponse,
    QuestionResultatsResponse,
    ReponseEnvoyee,
    ReponseRefusee,
    SessionQuizResponse,
)
from app.sessions.service import SessionService

router = APIRouter(prefix="/api/sessions", tags=["sessions"])


def get_diffuseur(connexion: HTTPConnection) -> Diffuseur:
    """The application's live-event hub."""
    diffuseur: Diffuseur = connexion.app.state.diffuseur
    return diffuseur


DiffuseurDep = Annotated[Diffuseur, Depends(get_diffuseur)]


def _avant(db: sqlite3.Connection, id_session: int) -> SessionRecord | None:
    """Session as it is before a teacher action, to compute the events it causes."""
    return SessionRepository(db).get_session(id_session)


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
    "/{code}/cloturer", response_model=SessionQuizResponse, response_model_by_alias=True
)
async def cloturer_seance(
    code: str,
    teacher: TeacherDep,
    db: DbDep,
    settings: SettingsDep,
    diffuseur: DiffuseurDep,
) -> SessionQuizResponse:
    """QM-28 : clôturer la séance du code (salle d'attente, en cours ou après la dernière
    question). Le code expire, ``question:fin`` part si une question était ouverte, puis
    ``session:fin`` à tous les écrans ; 409 sans diffusion si elle est déjà clôturée."""
    avant, reponse = ClotureSessionService(db).cloturer_seance(teacher, code)
    await diffuseur.publier_transition(db, avant, settings.database_path)
    return reponse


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
async def next_question(
    id_session: int,
    teacher: TeacherDep,
    db: DbDep,
    settings: SettingsDep,
    diffuseur: DiffuseurDep,
) -> SessionQuizResponse:
    """Close the current question and open the next one (or finish the quiz)."""
    avant = _avant(db, id_session)
    reponse = SessionService(db).next_question(teacher, id_session)
    assert avant is not None
    await diffuseur.publier_transition(db, avant, settings.database_path)
    return reponse


@router.post(
    "/{id_session}/questions/{id_question}/demarrer",
    response_model=SessionQuizResponse,
    response_model_by_alias=True,
)
async def start_question(
    id_session: int,
    id_question: int,
    teacher: TeacherDep,
    db: DbDep,
    settings: SettingsDep,
    diffuseur: DiffuseurDep,
) -> SessionQuizResponse:
    """QM-7: open the next question and start its server timer (``question:debut``)."""
    avant = _avant(db, id_session)
    reponse = SessionService(db).start_question(teacher, id_session, id_question)
    assert avant is not None
    await diffuseur.publier_transition(db, avant, settings.database_path)
    return reponse


@router.post(
    "/{id_session}/questions/{id_question}/clore",
    response_model=SessionQuizResponse,
    response_model_by_alias=True,
)
async def close_question(
    id_session: int,
    id_question: int,
    teacher: TeacherDep,
    db: DbDep,
    settings: SettingsDep,
    diffuseur: DiffuseurDep,
) -> SessionQuizResponse:
    """QM-7: « Clore maintenant » (``question:fin`` then ``classement:maj``)."""
    avant = _avant(db, id_session)
    reponse = SessionService(db).close_question(teacher, id_session, id_question)
    assert avant is not None
    await diffuseur.publier_transition(db, avant, settings.database_path)
    return reponse


# --- QM-7 : WebSocket de la séance ----------------------------------------------------------

# Close codes 4000 + HTTP status of the refusal: 4401, 4403, 4404.
_CODE_FERMETURE = 4000


def _identifier(
    db: sqlite3.Connection,
    websocket: WebSocket,
    settings: Settings,
    id_session: int,
    jeton: str | None,
) -> ParticipantRecord | None:
    """Student identified by ``?jeton=``, or owning teacher (``None``)."""
    sessions = SessionRepository(db)
    if sessions.get_session(id_session) is None:
        raise SessionNotFoundError()
    if jeton is None:
        SessionService(db).get_state(get_current_teacher(websocket, settings), id_session)
        return None
    participant = sessions.get_participant_by_token(jeton)
    if participant is None or participant.session_id != id_session:
        raise AccessDeniedError()
    return participant


async def _recevoir_reponse(
    db: sqlite3.Connection,
    websocket: WebSocket,
    diffuseur: Diffuseur,
    participant: ParticipantRecord,
    brut: str,
) -> None:
    """Handle one ``reponse:envoyer``: acknowledge or refuse it, update the teacher counter."""
    id_question: int | None = None
    try:
        contenu = json.loads(brut)
        if not isinstance(contenu, dict) or contenu.get("type") != "reponse:envoyer":
            return
        envoi = ReponseEnvoyee.model_validate(contenu.get("donnees"))
        id_question = envoi.id_question
        SessionService(db).answer(participant, envoi.id_question, envoi.choix)
    except (ValueError, ValidationError):
        refus = ReponseRefusee(
            id_question=id_question, erreur="VALIDATION", message="Réponse mal formée."
        )
        await websocket.send_json(message("reponse:refusee", refus))
        return
    except AppError as exc:
        refus = ReponseRefusee(id_question=id_question, erreur=exc.code, message=exc.message)
        await websocket.send_json(message("reponse:refusee", refus))
        return
    await websocket.send_json(
        message("reponse:accuseReception", AccuseReception(id_question=envoi.id_question))
    )
    session = SessionRepository(db).get_session(participant.session_id)
    assert session is not None
    await diffuseur.publier(session.id, [("enseignants", compteur(db, session))])


@router.websocket("/{id_session}/ws")
async def live(websocket: WebSocket, id_session: int, jeton: str | None = None) -> None:
    """Live events of a session: the teacher (JWT) or a student (``?jeton=``) connects here.

    On (re)connection the running question is sent again with its remaining time (RP12).
    """
    settings: Settings = websocket.app.state.settings
    diffuseur = get_diffuseur(websocket)
    db = connect(settings.database_path)
    try:
        try:
            participant = _identifier(db, websocket, settings, id_session, jeton)
        except AppError as exc:
            await websocket.close(code=_CODE_FERMETURE + exc.status_code, reason=exc.code)
            return
        await websocket.accept()
        diffuseur.connecter(id_session, websocket, participant.id if participant else None)
        try:
            session = SessionRepository(db).get_session(id_session)
            debut = question_debut(db, session) if session is not None else None
            if debut is not None:
                await websocket.send_json(debut)
            while True:
                brut = await websocket.receive_text()
                if participant is not None:
                    await _recevoir_reponse(db, websocket, diffuseur, participant, brut)
        except WebSocketDisconnect:
            pass
        finally:
            diffuseur.deconnecter(id_session, websocket)
    finally:
        db.close()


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
