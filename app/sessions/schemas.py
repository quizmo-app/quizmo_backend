"""Response models for QM-40 (CU3.4, consulter le classement)."""

from app.schemas_common import ApiModel


class LigneClassement(ApiModel):
    """One ranked row: rank, pseudo and score. Ties share the same ``rang``."""

    rang: int
    pseudo: str
    score: int
    est_moi: bool


class ClassementResponse(ApiModel):
    """Classement of a quiz session, as seen by the requesting participant."""

    id_session: int
    etat_session: str
    en_attente: bool
    top10: list[LigneClassement]
    ma_ligne: LigneClassement | None = None
