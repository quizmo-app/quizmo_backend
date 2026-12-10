"""HTTP routes for QM-12 quizzes, their CU1.7 update and deletion, QM-30 duplication and
the QM-24 barème."""

import json
from typing import Any

from fastapi import APIRouter, Request, Response, status

from app.dependencies import DbDep, TeacherDep
from app.exceptions import ValidationFailedError
from app.quizzes.schemas import BaremeResponse, QuizDetailResponse, QuizSummaryResponse
from app.quizzes.service import QuizService
from app.schemas_common import ValidationDetail

router = APIRouter(prefix="/api", tags=["quizzes"])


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
    "/cours/{id_cours}/quiz",
    response_model=QuizDetailResponse,
    response_model_by_alias=True,
    status_code=status.HTTP_201_CREATED,
)
async def create_quiz(
    id_cours: int,
    request: Request,
    response: Response,
    teacher: TeacherDep,
    db: DbDep,
) -> QuizDetailResponse:
    """Create a quiz, its questions, and its insertion in one atomic transaction."""
    service = QuizService(db)
    # Check course existence and ownership before parsing JSON so 403/404 take precedence.
    service_course_check = service
    service_course_check._require_owned_course(teacher, id_cours)  # pylint: disable=protected-access
    raw_body = await _read_json_body(request)
    created = service.create_quiz(teacher, id_cours, raw_body)
    response.headers["Location"] = f"/api/quiz/{created.id_quiz}"
    return created


@router.get(
    "/cours/{id_cours}/quiz",
    response_model=list[QuizSummaryResponse],
    response_model_by_alias=True,
)
def list_quizzes(
    id_cours: int,
    teacher: TeacherDep,
    db: DbDep,
) -> list[QuizSummaryResponse]:
    """List summary information for all quizzes in a course."""
    return QuizService(db).list_quizzes(teacher, id_cours)


@router.get(
    "/quiz/{id_quiz}",
    response_model=QuizDetailResponse,
    response_model_by_alias=True,
)
def get_quiz(
    id_quiz: int,
    teacher: TeacherDep,
    db: DbDep,
) -> QuizDetailResponse:
    """Read a full quiz including correct answers."""
    return QuizService(db).get_quiz(teacher, id_quiz)


@router.put(
    "/quiz/{id_quiz}",
    response_model=QuizDetailResponse,
    response_model_by_alias=True,
)
async def update_quiz(
    id_quiz: int,
    request: Request,
    teacher: TeacherDep,
    db: DbDep,
) -> QuizDetailResponse:
    """Update title, default duration and questions of a quiz (CU1.7)."""
    service = QuizService(db)
    # 404 / 403 / 409 take precedence over a 400 on the body.
    service.require_editable_quiz(teacher, id_quiz)
    raw_body = await _read_json_body(request)
    return service.update_quiz(teacher, id_quiz, raw_body)


@router.post(
    "/quiz/{id_quiz}/dupliquer",
    response_model=QuizDetailResponse,
    response_model_by_alias=True,
    status_code=status.HTTP_201_CREATED,
)
async def duplicate_quiz(
    id_quiz: int,
    request: Request,
    response: Response,
    teacher: TeacherDep,
    db: DbDep,
) -> QuizDetailResponse:
    """Duplicate a quiz into the same course or another course of the teacher (QM-30)."""
    service = QuizService(db)
    # 404 / 403 on the source quiz take precedence over a 400 on the body.
    service.require_owned_quiz(teacher, id_quiz)
    raw_body = await _read_json_body(request)
    copy = service.duplicate_quiz(teacher, id_quiz, raw_body)
    response.headers["Location"] = f"/api/quiz/{copy.id_quiz}"
    return copy


@router.delete("/quiz/{id_quiz}", status_code=status.HTTP_204_NO_CONTENT)
def delete_quiz(
    id_quiz: int,
    teacher: TeacherDep,
    db: DbDep,
) -> Response:
    """Delete a quiz, its questions and its insertions (CU1.7, confirmation on the front)."""
    QuizService(db).delete_quiz(teacher, id_quiz)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get(
    "/quiz/{id_quiz}/bareme",
    response_model=BaremeResponse,
    response_model_by_alias=True,
)
def get_bareme(
    id_quiz: int,
    teacher: TeacherDep,
    db: DbDep,
) -> BaremeResponse:
    """Read a quiz's type, bonus flag and per-question points (QM-24)."""
    return QuizService(db).get_bareme(teacher, id_quiz)


@router.put(
    "/quiz/{id_quiz}/bareme",
    response_model=BaremeResponse,
    response_model_by_alias=True,
)
async def update_bareme(
    id_quiz: int,
    request: Request,
    teacher: TeacherDep,
    db: DbDep,
) -> BaremeResponse:
    """Set a quiz's type (Noté/Sondage), bonus flag and per-question points (QM-24)."""
    raw_body = await _read_json_body(request)
    return QuizService(db).update_bareme(teacher, id_quiz, raw_body)
