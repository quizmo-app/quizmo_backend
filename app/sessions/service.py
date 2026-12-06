"""Business logic for QM-40 (CU3.4, consulter le classement)."""

import sqlite3

from app.exceptions import AccessDeniedError, AuthenticationError, SessionNotFoundError
from app.sessions.repository import ClassementLigne, SessionRepository
from app.sessions.schemas import ClassementResponse, LigneClassement

TOP = 10


def _classer(
    lignes: list[ClassementLigne], id_moi: int
) -> tuple[list[LigneClassement], LigneClassement | None]:
    """Attribue un rang (compétition : égalité = même rang, pas de trou après un rang isolé
    gardé — ex. 1, 2, 2, 4) et sépare le top 10 de la ligne du participant courant."""
    classees: list[LigneClassement] = []
    ma_ligne: LigneClassement | None = None
    for index, ligne in enumerate(lignes):
        rang = 1 + sum(1 for autre in lignes if autre.score > ligne.score)
        entree = LigneClassement(
            rang=rang,
            pseudo=ligne.pseudo,
            score=ligne.score,
            est_moi=ligne.id_participant == id_moi,
        )
        if index < TOP:
            classees.append(entree)
        if ligne.id_participant == id_moi:
            ma_ligne = entree
    return classees, ma_ligne


class SessionService:
    """Read-only access to a quiz session's classement."""

    def __init__(self, connection: sqlite3.Connection) -> None:
        self._conn = connection
        self._sessions = SessionRepository(connection)

    def consulter_classement(self, jeton: str, id_session: int) -> ClassementResponse:
        """Le classement vu par le participant propriétaire de ``jeton`` (RC-01 à RC-07, RC-09).

        Droits (RC-10) : jeton inconnu → 401 ; session inconnue → 404 ; jeton d'une autre
        session → 403.
        """
        moi = self._sessions.get_participant_by_token(jeton)
        if moi is None:
            raise AuthenticationError()
        session = self._sessions.get_session(id_session)
        if session is None:
            raise SessionNotFoundError()
        if moi.session_id != id_session:
            raise AccessDeniedError()

        if session.derniere_question_fermee == 0:
            # RC-02 : aucune question fermée, rien à classer.
            return ClassementResponse(
                id_session=session.id, etat_session=session.state, en_attente=True, top10=[],
                ma_ligne=None,
            )

        lignes = self._sessions.classement(id_session)
        top10, ma_ligne = _classer(lignes, moi.id)
        return ClassementResponse(
            id_session=session.id,
            etat_session=session.state,
            en_attente=False,
            top10=top10,
            ma_ligne=ma_ligne,
        )
