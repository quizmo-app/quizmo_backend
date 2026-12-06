"""HTTP routes for QM-40 (CU3.4, consulter le classement)."""

from fastapi import APIRouter

from app.dependencies import DbDep, ParticipantTokenDep
from app.sessions.schemas import ClassementResponse
from app.sessions.service import SessionService

router = APIRouter(prefix="/api/sessions", tags=["sessions"])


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
