"""Business rules of CU3.2: the animated leaderboard shown in the course or after a quiz."""

import sqlite3
from collections import defaultdict

from app.database import transaction, utc_now
from app.exceptions import AccessDeniedError, AuthenticationError, LeaderboardNotFoundError
from app.leaderboards.animation import PODIUM, LigneAnimee, calculer_deltas, classer
from app.leaderboards.repository import LeaderboardRecord, LeaderboardRepository
from app.leaderboards.schemas import ClassementAnimeResponse, LigneAnimeeResponse
from app.leaderboards.service import database_available
from app.sessions.repository import SessionRepository


def _ligne(ligne: LigneAnimee) -> LigneAnimeeResponse:
    return LigneAnimeeResponse(
        rang=ligne.rang,
        rang_precedent=ligne.rang_precedent,
        delta_rang=ligne.delta_rang,
        pseudo=ligne.pseudo,
        score=ligne.score,
    )


class AnimationClassementService:
    """Ranking of a leaderboard, compared with the one displayed before it."""

    def __init__(self, connection: sqlite3.Connection) -> None:
        self._conn = connection
        self._leaderboards = LeaderboardRepository(connection)
        self._sessions = SessionRepository(connection)

    def _leaderboard(self, leaderboard_id: int) -> LeaderboardRecord:
        leaderboard = self._leaderboards.get_leaderboard(leaderboard_id)
        if leaderboard is None:
            raise LeaderboardNotFoundError()
        return leaderboard

    def pour_enseignant(self, teacher_id: str, leaderboard_id: int) -> ClassementAnimeResponse:
        """The owner of the course: 404, then 403."""
        with database_available():
            leaderboard = self._leaderboard(leaderboard_id)
            if leaderboard.owner_ldap != teacher_id:
                raise AccessDeniedError()
            return self._preparer_affichage_anime(leaderboard)

    def pour_participant(self, jeton: str, leaderboard_id: int) -> ClassementAnimeResponse:
        """A student who joined a session of one of the leaderboard's quizzes: 401, 404, 403."""
        with database_available():
            participant = self._sessions.get_participant_by_token(jeton)
            if participant is None:
                raise AuthenticationError()
            leaderboard = self._leaderboard(leaderboard_id)
            session = self._sessions.get_session(participant.session_id)
            if session is None or not self._leaderboards.is_linked_quiz(
                leaderboard_id, session.quiz_id
            ):
                raise AccessDeniedError()
            return self._preparer_affichage_anime(leaderboard)

    def _preparer_affichage_anime(self, leaderboard: LeaderboardRecord) -> ClassementAnimeResponse:
        """Compute the current ranking and compare it with the one memorised.

        The memorised ranking only changes when the ranks or scores change, so every screen
        (projector, students) gets the same ``rangPrecedent`` until the next change.
        """
        with transaction(self._conn):
            scores: dict[str, float] = defaultdict(float)
            for session_id, coefficient in self._leaderboards.counted_sessions(leaderboard.id):
                for ligne in self._sessions.classement(session_id):
                    scores[ligne.pseudo] += coefficient * ligne.score
            actuels = classer(scores)
            if not actuels:
                # A1: no score yet, the front shows « En attente des premiers résultats ».
                return ClassementAnimeResponse(
                    nom=leaderboard.title, date_maj=None, podium=[], lignes=[]
                )

            classement = {pseudo: [rang, score] for rang, pseudo, score in actuels}
            memorise = self._leaderboards.get_affichage(leaderboard.id)
            if memorise is not None and memorise[0] == classement:
                precedents, date_maj = memorise[1], memorise[2]
            else:
                precedents = (
                    {pseudo: valeurs[0] for pseudo, valeurs in memorise[0].items()}
                    if memorise is not None
                    else None
                )
                date_maj = utc_now()
                self._leaderboards.save_affichage(leaderboard.id, classement, precedents, date_maj)

        lignes = [_ligne(ligne) for ligne in calculer_deltas(actuels, precedents)]
        return ClassementAnimeResponse(
            nom=leaderboard.title, date_maj=date_maj, podium=lignes[:PODIUM], lignes=lignes
        )
