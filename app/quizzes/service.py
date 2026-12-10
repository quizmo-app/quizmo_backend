"""Business logic for QM-12 quiz creation and retrieval."""

import sqlite3
from typing import Any

from pydantic import ValidationError

from app.courses.repository import CourseRepository
from app.database import transaction
from app.exceptions import (
    AccessDeniedError,
    CourseLockedError,
    CourseNotFoundError,
    InternalStorageError,
    QuestionsWithoutCorrectAnswerError,
    QuizInSessionError,
    QuizNotFoundError,
    ValidationFailedError,
)
from app.medias.repository import MediaRepository
from app.medias.schemas import ImageQuestion
from app.quizzes.repository import QuizRepository
from app.presentations.repository import PresentationRepository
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
    QuizDuplicateRequest,
    QuizSummaryResponse,
    QuizUpdateRequest,
)
from app.schemas_common import (
    InsertionInfo,
    detail_from_pydantic_error,
    is_valid_position,
    position_detail,
)

COPY_SUFFIX = " (Copie)"
MSG_QUIZ_LOCKED = (
    "Ce cours est en cours de présentation. "
    "Terminez la séance avant de modifier ou supprimer ce quiz."
)
MSG_TARGET_LOCKED = (
    "Le cours cible est en cours de présentation. Terminez la séance avant d'y copier un quiz."
)


class QuizService:
    """Create and read quizzes attached to courses."""

    def __init__(self, connection: sqlite3.Connection) -> None:
        self._conn = connection
        self._courses = CourseRepository(connection)
        self._quizzes = QuizRepository(connection)
        self._presentations = PresentationRepository(connection)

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

    def _require_not_presented(self, course_id: int, message: str = MSG_QUIZ_LOCKED) -> None:
        """An unfinished QM-14 presentation locks the course and its quizzes (CU1.7 R17-08)."""
        if self._presentations.get_unfinished(course_id) is not None:
            raise CourseLockedError(message)

    def require_owned_quiz(
        self, teacher_id: str, quiz_id: int
    ) -> tuple[QuizRecord, list[QuestionRecord]]:
        """The quiz exists (404) and its course belongs to the teacher (403)."""
        result = self._quizzes.get_quiz(quiz_id)
        if result is None:
            raise QuizNotFoundError()
        self._require_owned_course(teacher_id, result[0].course_id)
        return result

    def require_editable_quiz(
        self, teacher_id: str, quiz_id: int
    ) -> tuple[QuizRecord, list[QuestionRecord]]:
        """CU1.7 controls, before the body is read: 404, 403, then 409 (course presented)."""
        result = self.require_owned_quiz(teacher_id, quiz_id)
        self._require_not_presented(result[0].course_id)
        return result

    def duplicate_quiz(self, teacher_id: str, quiz_id: int, raw_body: Any) -> QuizDetailResponse:
        """Copy a quiz and its questions into one of the teacher's courses (QM-30).

        Controls: source 404/403, body 400, target course 404/403, target presented 409,
        target page 400. The copy, its questions, their image links and its insertion form one
        transaction; no session or result is copied.
        """
        source, _ = self.require_owned_quiz(teacher_id, quiz_id)
        try:
            payload = QuizDuplicateRequest.model_validate(raw_body)
        except ValidationError as exc:
            details = [detail_from_pydantic_error(err) for err in exc.errors()]
            raise ValidationFailedError(details) from exc
        target_id = (
            payload.id_cours_cible if payload.id_cours_cible is not None else source.course_id
        )
        self._require_owned_course(teacher_id, target_id)
        self._require_not_presented(target_id, MSG_TARGET_LOCKED)

        with transaction(self._conn):
            # Read again under the write lock, so the copy matches one state of the source.
            self._require_not_presented(target_id, MSG_TARGET_LOCKED)
            current = self._quizzes.get_quiz(quiz_id)
            if current is None:
                raise QuizNotFoundError()
            quiz, questions = current
            version = self._courses.get_active_version(target_id)
            if version is None:
                raise InternalStorageError("Aucune version active pour ce cours")
            page = payload.position_apres_page
            if page is not None and not is_valid_position(page, version.page_count):
                message = (
                    f"La page doit être comprise entre 1 et {version.page_count}"
                    " (nombre de pages du cours cible)."
                )
                raise ValidationFailedError(
                    [position_detail("positionApresPage", message)], message=message
                )

            copy_id = self._quizzes.create_quiz(
                target_id, quiz.title + COPY_SUFFIX, quiz.default_duration, quiz.mode
            )
            self._copy_questions(quiz_id, questions, copy_id)
            if page is None and target_id == quiz.course_id and quiz.insertion_id is not None:
                previous = next(
                    item
                    for item in self._courses.list_insertions_for_version(version.id)
                    if item.id == quiz.insertion_id
                )
                self._courses.add_insertion_after(previous, "QUIZ", copy_id)
            else:
                page = page if page is not None else version.page_count
                fingerprint = version.page_fingerprints[page - 1]
                self._courses.add_insertion(
                    target_id, version.id, "QUIZ", copy_id, page, fingerprint
                )

        return self.get_quiz(teacher_id, copy_id)

    def _copy_questions(self, quiz_id: int, questions: list[QuestionRecord], copy_id: int) -> None:
        """Copy the questions of a quiz into its copy (QM-30), with their image links.

        The copy shares each image file (QM-26): the file is deleted only once orphaned.
        """
        medias = MediaRepository(self._conn)
        images = medias.medias_du_quiz(quiz_id)
        for question in questions:
            question_copy = self._quizzes.add_question(
                copy_id,
                question.position,
                question.type,
                question.statement,
                question.duration,
                question.configuration,
            )
            if question.id in images:
                medias.associer(question_copy.id, images[question.id].id)

    def update_quiz(self, teacher_id: str, quiz_id: int, raw_body: Any) -> QuizDetailResponse:
        """Replace title, default duration and questions in one transaction (CU1.7).

        Questions carrying an ``idQuestion`` are updated in place, the others are added, and
        the existing ones missing from the list are deleted. Validation runs inside the
        transaction, so a 400 rolls it back: nothing is written on error.
        """
        quiz, _ = self.require_editable_quiz(teacher_id, quiz_id)
        try:
            payload = QuizUpdateRequest.model_validate(raw_body)
        except ValidationError as exc:
            details = [detail_from_pydantic_error(err) for err in exc.errors()]
            raise ValidationFailedError(details, message="Le quiz contient des erreurs") from exc

        with transaction(self._conn):
            # Read again under the write lock: a concurrent request may have started a
            # presentation, deleted the quiz or changed its questions in the meantime.
            self._require_not_presented(quiz.course_id)
            current = self._quizzes.get_quiz(quiz_id)
            if current is None:
                raise QuizNotFoundError()
            existing_ids = {question.id for question in current[1]}
            details = payload.valider(existing_ids)
            if details:
                raise ValidationFailedError(details, message="Le quiz contient des erreurs")

            assert payload.titre is not None
            assert payload.duree_defaut is not None
            assert payload.questions is not None
            kept_ids = {q.id_question for q in payload.questions if q.id_question is not None}

            self._quizzes.update_quiz(quiz_id, payload.titre.strip(), payload.duree_defaut)
            for question_id in existing_ids - kept_ids:
                self._quizzes.delete_question(question_id)
            for position, question in enumerate(payload.questions, start=1):
                statement = (question.enonce or "").strip()
                duration = question.duree or payload.duree_defaut
                configuration = question.normalized_configuration()
                if question.id_question is None:
                    self._quizzes.add_question(
                        quiz_id, position, question.type, statement, duration, configuration
                    )
                else:
                    self._quizzes.update_question(
                        question.id_question,
                        position,
                        question.type,
                        statement,
                        duration,
                        configuration,
                    )

        return self.get_quiz(teacher_id, quiz_id)

    def delete_quiz(self, teacher_id: str, quiz_id: int) -> None:
        """Delete a quiz with its questions and its insertions in every version (CU1.7)."""
        quiz, _ = self.require_editable_quiz(teacher_id, quiz_id)
        with transaction(self._conn):
            self._require_not_presented(quiz.course_id)
            self._quizzes.delete_quiz(quiz_id)

    def get_quiz(self, teacher_id: str, quiz_id: int) -> QuizDetailResponse:
        """Read one quiz with its questions and correct answers."""
        result = self._quizzes.get_quiz(quiz_id)
        if result is None:
            raise QuizNotFoundError()
        quiz, questions = result
        self._require_owned_course(teacher_id, quiz.course_id)
        images = MediaRepository(self._conn).medias_du_quiz(quiz.id)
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
                    image=ImageQuestion.depuis(images[item.id]) if item.id in images else None,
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
