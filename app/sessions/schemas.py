"""Pydantic schemas for quiz sessions: QM-15 (teacher side) and QM-40 (classement)."""

from pydantic import Field

from app.schemas_common import ApiModel


class QuestionEnCoursResponse(ApiModel):
    """Question currently open; its timer started at ``ouverteLe`` for ``duree`` seconds."""

    id_question: int
    ordre: int
    type: str
    enonce: str
    duree: int
    ouverte_le: str


class LigneClassementResponse(ApiModel):
    """One line of the final ranking (equal scores share the same rank)."""

    rang: int
    pseudo: str
    score: int


class SessionQuizResponse(ApiModel):
    """State of a quiz session, polled by the teacher screen."""

    id_session: int
    id_quiz: int
    code: str
    lien: str
    etat: str
    nb_participants: int
    nb_questions: int
    question_courante: QuestionEnCoursResponse | None = None
    classement: list[LigneClassementResponse] = Field(default_factory=list)


class LigneClassement(ApiModel):
    """One ranked row seen by a participant (QM-40). Ties share the same ``rang``."""

    rang: int
    pseudo: str
    score: int
    est_moi: bool


class ClassementResponse(ApiModel):
    """Classement of a quiz session, as seen by the requesting participant (QM-40)."""

    id_session: int
    etat_session: str
    en_attente: bool
    top10: list[LigneClassement]
    ma_ligne: LigneClassement | None = None
