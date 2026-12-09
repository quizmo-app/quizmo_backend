"""Business logic for QM-12 quiz creation and retrieval."""

import sqlite3
from typing import Any

from pydantic import ValidationError

from app.courses.repository import CourseRepository
from app.database import transaction
from app.exceptions import (
    AccessDeniedError,
    CourseNotFoundError,
    InternalStorageError,
    QuestionsWithoutCorrectAnswerError,
    QuizInSessionError,
    QuizNotFoundError,
    ValidationFailedError,
)
from app.presentations.service import current_running_quiz_id
from app.quizzes.bareme import has_correct_answer
from app.quizzes.repository import QuestionRecord, QuizRecord, QuizRepository
from app.quizzes.schemas import (
    BaremeResponse,
    BaremeUpdateRequest,
    QuestionBaremeResponse,
    QuestionResponse,
    QuizCreateRequest,
    QuizDetailResponse,
    QuizSummaryResponse,
)
from app.schemas_common import InsertionInfo, detail_from_pydantic_error


class QuizService:
    """Create and read quizzes attached to courses."""

    def __init__(self, connection: sqlite3.Connection) -> None:
        self._conn = connection
        self._courses = CourseRepository(connection)
        self._quizzes = QuizRepository(connection)

    def _require_owned_course(self, teacher_id: str, course_id: int) -> None:
        course = self._courses.get_course(course_id)
        if course is None:
            raise CourseNotFoundError()
        if course.owner_ldap != teacher_id:
            raise AccessDeniedError()

    def create_quiz(
        self, teacher_id: str, course_id: int, raw_body: Any
    ) -> QuizDetailResponse:
        """Check access, parse & validate payload, and save quiz+questions+insertion atomically."""
        self._require_owned_course(teacher_id, course_id)
        version = self._courses.get_active_version(course_id)
        if version is None:
            raise InternalStorageError("Aucune version active pour ce cours")

        try:
            payload = QuizCreateRequest.model_validate(raw_body)
        except ValidationError as exc:
            details = [detail_from_pydantic_error(err) for err in exc.errors()]
            raise ValidationFailedError(details, message="Le quiz contient des erreurs") from exc

        details = payload.valider(version.page_count)
        if details:
            raise ValidationFailedError(details, message="Le quiz contient des erreurs")

        assert payload.titre is not None
        assert payload.duree_defaut is not None
        assert payload.apres_page is not None
        assert payload.questions is not None

        clean_title = payload.titre.strip()
        fingerprint = version.page_fingerprints[payload.apres_page - 1]

        with transaction(self._conn):
            quiz_id = self._quizzes.create_quiz(
                course_id=course_id,
                title=clean_title,
                default_duration=payload.duree_defaut,
                mode="NOTE",
            )
            insertion_id, _ = self._courses.add_insertion(
                course_id=course_id,
                version_id=version.id,
                item_type="QUIZ",
                item_id=quiz_id,
                after_page=payload.apres_page,
                page_fingerprint=fingerprint,
            )
            saved_questions = [
                self._quizzes.add_question(
                    quiz_id=quiz_id,
                    position=idx,
                    question_type=question.type,
                    statement=(question.enonce or "").strip(),
                    duration=question.duree or payload.duree_defaut,
                    configuration=question.normalized_configuration(),
                )
                for idx, question in enumerate(payload.questions, start=1)
            ]

        return QuizDetailResponse(
            id_quiz=quiz_id,
            id_cours=course_id,
            titre=clean_title,
            mode="NOTE",
            duree_defaut=payload.duree_defaut,
            insertion=InsertionInfo(
                id_insertion=insertion_id,
                id_version=version.id,
                apres_page=payload.apres_page,
            ),
            questions=[
                QuestionResponse(
                    id_question=item.id,
                    ordre=item.position,
                    type=item.type,
                    enonce=item.statement,
                    duree=item.duration,
                    configuration=item.configuration,
                )
                for item in saved_questions
            ],
        )

    def list_quizzes(self, teacher_id: str, course_id: int) -> list[QuizSummaryResponse]:
        """List quizzes for a course owned by ``teacher_id``."""
        self._require_owned_course(teacher_id, course_id)
        return [
            QuizSummaryResponse(
                id_quiz=item.id,
                titre=item.title,
                nb_questions=item.question_count,
                apres_page=item.after_page,
            )
            for item in self._quizzes.list_by_course(course_id)
        ]

    def get_quiz(self, teacher_id: str, quiz_id: int) -> QuizDetailResponse:
        """Read one quiz with its questions and correct answers."""
        result = self._quizzes.get_quiz(quiz_id)
        if result is None:
            raise QuizNotFoundError()
        quiz, questions = result
        self._require_owned_course(teacher_id, quiz.course_id)
        insertion = None
        if (
            quiz.insertion_id is not None
            and quiz.version_id is not None
            and quiz.after_page is not None
        ):
            insertion = InsertionInfo(
                id_insertion=quiz.insertion_id,
                id_version=quiz.version_id,
                apres_page=quiz.after_page,
            )
        return QuizDetailResponse(
            id_quiz=quiz.id,
            id_cours=quiz.course_id,
            titre=quiz.title,
            mode=quiz.mode,
            duree_defaut=quiz.default_duration,
            insertion=insertion,
            questions=[
                QuestionResponse(
                    id_question=item.id,
                    ordre=item.position,
                    type=item.type,
                    enonce=item.statement,
                    duree=item.duration,
                    configuration=item.configuration,
                )
                for item in questions
            ],
        )

    @staticmethod
    def _build_bareme_response(
        quiz: QuizRecord, questions: list[QuestionRecord]
    ) -> BaremeResponse:
        masked = quiz.mode == "SONDAGE"
        return BaremeResponse(
            id_quiz=quiz.id,
            type=quiz.mode,
            bonus_actif=None if masked else quiz.bonus_actif,
            points_max=None if masked else sum(question.points for question in questions),
            questions=[
                QuestionBaremeResponse(
                    id_question=question.id, points=None if masked else question.points
                )
                for question in questions
            ],
        )

    def get_bareme(self, teacher_id: str, quiz_id: int) -> BaremeResponse:
        """Read a quiz's type, bonus flag and per-question points (QM-24 RB-01)."""
        result = self._quizzes.get_quiz(quiz_id)
        if result is None:
            raise QuizNotFoundError()
        quiz, questions = result
        self._require_owned_course(teacher_id, quiz.course_id)
        return self._build_bareme_response(quiz, questions)

    def update_bareme(
        self, teacher_id: str, quiz_id: int, raw_body: Any
    ) -> BaremeResponse:
        """Validate and save a quiz's type, bonus flag and per-question points (QM-24)."""
        result = self._quizzes.get_quiz(quiz_id)
        if result is None:
            raise QuizNotFoundError()
        quiz, questions = result
        self._require_owned_course(teacher_id, quiz.course_id)
        if current_running_quiz_id(self._conn, quiz.course_id) == quiz.id:
            raise QuizInSessionError()

        try:
            payload = BaremeUpdateRequest.model_validate(raw_body)
        except ValidationError as exc:
            details = [detail_from_pydantic_error(err) for err in exc.errors()]
            raise ValidationFailedError(details, message="Le barème contient des erreurs") from exc

        known_ids = {question.id for question in questions}
        details = payload.valider(known_ids)
        if details:
            raise ValidationFailedError(details, message="Le barème contient des erreurs")

        if payload.type == "NOTE":
            missing = [
                question.id
                for question in questions
                if not has_correct_answer(question.type, question.configuration)
            ]
            if missing:
                raise QuestionsWithoutCorrectAnswerError(missing)

        points_by_question = {item.id_question: item.points for item in payload.questions}
        with transaction(self._conn):
            self._quizzes.update_bareme(
                quiz_id, payload.type, payload.bonus_actif, points_by_question
            )

        updated = self._quizzes.get_quiz(quiz_id)
        assert updated is not None
        return self._build_bareme_response(*updated)
