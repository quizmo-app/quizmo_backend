"""HTTP routes of CU3.1 to CU3.3: create, display (animated), modify or delete a leaderboard."""

import json
from typing import Any

from fastapi import APIRouter, Request, Response, status

from app.dependencies import (
    DbDep,
    SettingsDep,
    TeacherDep,
    get_current_teacher,
    get_participant_token,
)
from app.exceptions import AuthenticationError, ValidationFailedError
from app.leaderboards.affichage import AnimationClassementService
from app.leaderboards.schemas import ClassementAnimeResponse, LeaderboardResponse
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


@router.post(
    "",
    response_model=LeaderboardResponse,
    response_model_by_alias=True,
    status_code=status.HTTP_201_CREATED,
)
async def create_leaderboard(
    request: Request, response: Response, teacher: TeacherDep, db: DbDep
) -> LeaderboardResponse:
    """Configurer un leaderboard : ``{idCours, nom, quizLies: [{idQuiz, coefficient}]}``.

    ``quizLies`` peut être vide ou absent ; le coefficient vaut 1 par défaut.
    """
    raw_body = await _read_json_body(request)
    created = LeaderboardService(db).create_leaderboard(teacher, raw_body)
    response.headers["Location"] = f"/api/leaderboards/{created.id_leaderboard}"
    return created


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


@router.get(
    "/{id_leaderboard}/affichage",
    response_model=ClassementAnimeResponse,
    response_model_by_alias=True,
)
def afficher_leaderboard(
    id_leaderboard: int, request: Request, settings: SettingsDep, db: DbDep
) -> ClassementAnimeResponse:
    """Podium et classement animés d'un leaderboard : ``rangPrecedent`` et ``deltaRang`` par
    rapport au classement affiché avant.

    Lu par l'enseignant du cours (JWT) ou par un étudiant d'une séance d'un de ses quiz (jeton
    de participant en ``Authorization: Bearer``).
    """
    service = AnimationClassementService(db)
    try:
        teacher = get_current_teacher(request, settings)
    except AuthenticationError:
        return service.pour_participant(get_participant_token(request), id_leaderboard)
    return service.pour_enseignant(teacher, id_leaderboard)
