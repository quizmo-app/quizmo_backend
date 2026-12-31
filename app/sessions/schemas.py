"""Pydantic schemas for quiz sessions: QM-15 (teacher side), QM-40 (classement), QM-21
(results of a question) and QM-7 live events."""

from pydantic import Field

from app.medias.schemas import ImageQuestion
from app.schemas_common import ApiModel


class QuestionEnCoursResponse(ApiModel):
    """Question currently open; its timer started at ``ouverteLe`` for ``duree`` seconds."""

    id_question: int
    ordre: int
    type: str
    enonce: str
    duree: int
    ouverte_le: str
    etat: str = "EN_COURS"  # QM-7 : EN_COURS, puis CLOSE à la fin du chrono ou sur « Clore »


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


# --- QM-7 : messages WebSocket ``{"type": ..., "donnees": {...}}`` ---------------------------


class ChoixQuestion(ApiModel):
    """One option shown to the students; never says whether it is right."""

    id: str
    libelle: str


class QuestionDebut(ApiModel):
    """``question:debut``: question opened (also sent again on reconnection, RP12)."""

    id_question: int
    ordre: int
    type: str
    enonce: str
    choix: list[ChoixQuestion]
    choix_multiple: bool
    image: ImageQuestion | None
    duree: int
    ouverte_le: str
    temps_restant: float


class ReponseEnvoyee(ApiModel):
    """``reponse:envoyer`` sent by a student; any client timestamp is ignored (RP05)."""

    id_question: int
    choix: list[str]


class AccuseReception(ApiModel):
    """``reponse:accuseReception``: the answer is recorded; the result comes at the closing."""

    id_question: int


class ReponseRefusee(ApiModel):
    """``reponse:refusee``: duplicate, late or invalid answer; the score is unchanged."""

    id_question: int | None
    erreur: str
    message: str


class Compteur(ApiModel):
    """``compteur:maj`` (teacher): answers received so far for the open question."""

    id_question: int
    nb_reponses: int
    nb_participants: int


class RepartitionChoix(ApiModel):
    """How many students picked one option."""

    id: str
    libelle: str
    correcte: bool
    nb_reponses: int


class QuestionFinEnseignant(ApiModel):
    """``question:fin`` (teacher): right answer and distribution of the answers."""

    id_question: int
    sondage: bool  # QM-24 RB-14 : pas de bonne réponse ni de classement
    bonne_reponse: list[str]
    repartition: list[RepartitionChoix]
    nb_reponses: int
    nb_participants: int


class QuestionFinEtudiant(ApiModel):
    """``question:fin`` (one student): right or wrong, points earned and total score."""

    id_question: int
    sondage: bool  # QM-24 RB-14 : pas de bonne réponse ni de classement
    bonne_reponse: list[str]
    a_repondu: bool
    est_correcte: bool
    points_gagnes: int
    score_total: int


class ClassementEvenement(ApiModel):
    """``classement:maj`` after each question, ``session:fin`` (final podium) at the end."""

    classement: list[LigneClassementResponse]


class SessionFinEvenement(ClassementEvenement):
    """``session:fin``: the final podium, plus the closed code and closing time (QM-28)."""

    code_session: str
    statut: str
    cloturee_a: str | None
