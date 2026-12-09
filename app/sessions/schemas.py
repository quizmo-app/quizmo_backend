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


class RepartitionOptionResponse(ApiModel):
    """QM-21 (RR-01, RR-02): how many participants picked this QCM option."""

    id_option: str
    libelle: str
    nombre: int
    pourcentage: int
    correcte: bool | None


class RepartitionPaireResponse(ApiModel):
    """QM-21 (RR-08): percentage of answers that matched this RELIER pair right."""

    gauche: str
    droite: str
    pourcentage: int


class RepartitionLibreResponse(ApiModel):
    """QM-21 (RR-09): one grouped LIBRE answer (or the trailing « Autres » bucket)."""

    reponse: str
    nombre: int
    pourcentage: int
    correcte: bool | None


class QuestionResultatsResponse(ApiModel):
    """Results of one closed question (QM-21): anonymous, no participant is ever named."""

    id_question: int
    type: str
    enonce: str
    nb_participants: int
    nb_reponses: int
    taux_reussite: int | None
    temps_moyen: float | None
    repartition_options: list[RepartitionOptionResponse] | None = None
    repartition_paires: list[RepartitionPaireResponse] | None = None
    repartition_libre: list[RepartitionLibreResponse] | None = None
