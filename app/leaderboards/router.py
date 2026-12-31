"""HTTP routes of CU3.3: modify or delete a leaderboard."""

import json
from typing import Any

from fastapi import APIRouter, Request, Response, status

from app.dependencies import DbDep, TeacherDep
from app.exceptions import ValidationFailedError
from app.leaderboards.schemas import LeaderboardResponse
from app.leaderboards.service import LeaderboardService
from app.schemas_common import ValidationDetail

router = APIRouter(prefix="/api/leaderboards", tags=["leaderboards"])


async def _read_json_body(request: Request) -> Any:
    """Parse the body by hand, so access checks can run before any body validation."""
    raw_bytes = await request.body()
    try:
        return json.loads(raw_bytes) if raw_bytes else {}
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise ValidationFailedError(
            [ValidationDetail(champ="body", code="CHAMP_INVALIDE", message="Corps JSON invalide")]
        ) from exc


@router.put("/{id_leaderboard}", response_model=LeaderboardResponse, response_model_by_alias=True)
async def update_leaderboard(
    id_leaderboard: int,
    request: Request,
    teacher: TeacherDep,
    db: DbDep,
) -> LeaderboardResponse:
    """Modifier le nom, les quiz et les coefficients d'un leaderboard : ``{nom, quizLies}``."""
    service = LeaderboardService(db)
    # 404 / 403 take precedence over a 400 on the body.
    service.require_owned_leaderboard(teacher, id_leaderboard)
    raw_body = await _read_json_body(request)
    return service.update_leaderboard(teacher, id_leaderboard, raw_body)


@router.delete("/{id_leaderboard}", status_code=status.HTTP_204_NO_CONTENT)
def delete_leaderboard(id_leaderboard: int, teacher: TeacherDep, db: DbDep) -> Response:
    """Supprimer un leaderboard et ses emplacements dans le cours ; les quiz et leurs résultats
    restent (confirmation sur le front)."""
    LeaderboardService(db).delete_leaderboard(teacher, id_leaderboard)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
