"""QM-7: live events of a quiz session over WebSocket, and the server timer of each question.

Every message is ``{"type": "<évènement>", "donnees": {...}}`` (camelCase keys). The connections
and the timers live in memory, in the ``Diffuseur`` stored on ``app.state``: the server must run
a single worker process.
"""

import asyncio
import logging
import sqlite3
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

from fastapi import WebSocket

from app.database import connect
from app.medias.repository import MediaRepository
from app.medias.schemas import ImageQuestion
from app.quizzes.repository import QuestionRecord, QuizRepository
from app.schemas_common import ApiModel
from app.sessions.repository import SessionRecord, SessionRepository
from app.sessions.schemas import (
    ChoixQuestion,
    ClassementEvenement,
    LigneClassementResponse,
    Compteur,
    QuestionDebut,
    QuestionFinEnseignant,
    QuestionFinEtudiant,
    RepartitionChoix,
    SessionFinEvenement,
)
from app.sessions.service import SessionService, classer, etat_question, secondes_ecoulees

LOGGER = logging.getLogger(__name__)

Cible = Literal["tous", "enseignants"] | int  # an int targets one participant
Evenement = tuple[Cible, dict[str, Any]]


def message(type_evenement: str, donnees: ApiModel) -> dict[str, Any]:
    """One WebSocket message."""
    return {"type": type_evenement, "donnees": donnees.model_dump(by_alias=True)}


# --- Construction des évènements (lecture seule) --------------------------------------------


def _question_courante(connexion: sqlite3.Connection, session: SessionRecord) -> QuestionRecord:
    result = QuizRepository(connexion).get_quiz(session.quiz_id)
    assert result is not None
    return result[1][session.question_courante - 1]


def question_debut(connexion: sqlite3.Connection, session: SessionRecord) -> dict[str, Any] | None:
    """``question:debut`` for the running question, or ``None`` if none is running (RP01, RP12)."""
    if etat_question(session) != "EN_COURS":
        return None
    question = _question_courante(connexion, session)
    restant = question.duration - secondes_ecoulees(session)
    if restant <= 0:
        return None
    media = MediaRepository(connexion).media_de_question(question.id)
    options = question.configuration.get("options", [])
    assert session.question_ouverte_le is not None
    return message(
        "question:debut",
        QuestionDebut(
            id_question=question.id,
            ordre=question.position,
            type=question.type,
            enonce=question.statement,
            choix=[ChoixQuestion(id=str(o["id"]), libelle=str(o["libelle"])) for o in options],
            choix_multiple=bool(question.configuration.get("choixMultiple", False)),
            image=ImageQuestion.depuis(media) if media is not None else None,
            duree=question.duration,
            ouverte_le=session.question_ouverte_le,
            temps_restant=round(restant, 3),
        ),
    )


def compteur(connexion: sqlite3.Connection, session: SessionRecord) -> dict[str, Any]:
    """``compteur:maj`` for the teacher (RP02)."""
    repository = SessionRepository(connexion)
    question = _question_courante(connexion, session)
    return message(
        "compteur:maj",
        Compteur(
            id_question=question.id,
            nb_reponses=len(repository.list_reponses_for_question(session.id, question.id)),
            nb_participants=repository.count_participants(session.id),
        ),
    )


def _est_sondage(connexion: sqlite3.Connection, session: SessionRecord) -> bool:
    """A Sondage quiz (QM-24 RB-14): no right answer shown, no points, no ranking."""
    result = QuizRepository(connexion).get_quiz(session.quiz_id)
    return result is not None and result[0].mode == "SONDAGE"


def classement(
    connexion: sqlite3.Connection, session: SessionRecord, type_evenement: str
) -> Evenement:
    """``classement:maj`` (RP09) or ``session:fin`` (RP14), sent to everyone.

    A Sondage has no ranking (RB-14): ``session:fin`` still ends the session, with an empty podium.
    """
    lignes: list[LigneClassementResponse] = []
    if not _est_sondage(connexion, session):
        lignes = classer(SessionRepository(connexion).classement(session.id))
    if type_evenement == "session:fin":
        fin = SessionFinEvenement(
            classement=lignes,
            code_session=session.code,
            statut=session.state,
            cloturee_a=session.ended_at,
        )
        return "tous", message(type_evenement, fin)
    return "tous", message(type_evenement, ClassementEvenement(classement=lignes))


def question_fin(connexion: sqlite3.Connection, session: SessionRecord) -> list[Evenement]:
    """``question:fin`` for the teacher and for each student, then ``classement:maj`` (RP06).

    In a Sondage (RB-14) the right answer is never sent and there is no ``classement:maj``;
    ``sondage`` tells the screens to show the answers without marking any of them right or wrong.
    """
    repository = SessionRepository(connexion)
    question = _question_courante(connexion, session)
    sondage = _est_sondage(connexion, session)
    options = question.configuration.get("options", [])
    bonne_reponse = [] if sondage else [str(o["id"]) for o in options if o.get("correcte")]
    reponses = repository.list_reponses_for_question(session.id, question.id)
    scores = repository.classement(session.id)
    evenements: list[Evenement] = [
        (
            "enseignants",
            message(
                "question:fin",
                QuestionFinEnseignant(
                    id_question=question.id,
                    sondage=sondage,
                    bonne_reponse=bonne_reponse,
                    repartition=[
                        RepartitionChoix(
                            id=str(o["id"]),
                            libelle=str(o["libelle"]),
                            correcte=not sondage and bool(o.get("correcte")),
                            nb_reponses=sum(str(o["id"]) in r.choix for r in reponses),
                        )
                        for o in options
                    ],
                    nb_reponses=len(reponses),
                    nb_participants=len(scores),
                ),
            ),
        )
    ]
    par_participant = {r.participant_id: r for r in reponses}
    for ligne in scores:
        reponse = par_participant.get(ligne.id_participant)
        evenements.append(
            (
                ligne.id_participant,
                message(
                    "question:fin",
                    QuestionFinEtudiant(
                        id_question=question.id,
                        sondage=sondage,
                        bonne_reponse=bonne_reponse,
                        a_repondu=reponse is not None,
                        est_correcte=not sondage and reponse is not None and reponse.est_correcte,
                        points_gagnes=reponse.points if reponse is not None else 0,
                        score_total=ligne.score,
                    ),
                ),
            )
        )
    if not sondage:
        evenements.append(classement(connexion, session, "classement:maj"))
    return evenements


# --- Connexions et diffusion ----------------------------------------------------------------


@dataclass
class _Salle:
    enseignants: set[WebSocket] = field(default_factory=set)
    etudiants: dict[WebSocket, int] = field(default_factory=dict)  # socket -> participant


class Diffuseur:
    """Open WebSockets of each session and pending question timers (one per app)."""

    def __init__(self) -> None:
        self._salles: dict[int, _Salle] = {}
        self._chronos: set[asyncio.Task[None]] = set()

    def connecter(self, session_id: int, websocket: WebSocket, participant_id: int | None) -> None:
        """Register a teacher (``participant_id`` is ``None``) or a student socket."""
        salle = self._salles.setdefault(session_id, _Salle())
        if participant_id is None:
            salle.enseignants.add(websocket)
        else:
            salle.etudiants[websocket] = participant_id

    def deconnecter(self, session_id: int, websocket: WebSocket) -> None:
        """Forget a closed socket."""
        salle = self._salles.get(session_id)
        if salle is None:
            return
        salle.enseignants.discard(websocket)
        salle.etudiants.pop(websocket, None)
        if not salle.enseignants and not salle.etudiants:
            del self._salles[session_id]

    def _destinataires(self, salle: _Salle, cible: Cible) -> list[WebSocket]:
        if cible == "enseignants":
            return list(salle.enseignants)
        if cible == "tous":
            return [*salle.enseignants, *salle.etudiants]
        return [ws for ws, participant in salle.etudiants.items() if participant == cible]

    async def publier(self, session_id: int, evenements: Iterable[Evenement]) -> None:
        """Send each event to its target; a socket that fails is dropped."""
        salle = self._salles.get(session_id)
        if salle is None:
            return
        for cible, contenu in evenements:
            for websocket in self._destinataires(salle, cible):
                try:
                    await websocket.send_json(contenu)
                except Exception:  # pylint: disable=broad-exception-caught
                    self.deconnecter(session_id, websocket)

    async def publier_transition(
        self,
        connexion: sqlite3.Connection,
        avant: SessionRecord,
        database_path: Path,
    ) -> None:
        """Events caused by a teacher action, comparing the session before and after it."""
        apres = SessionRepository(connexion).get_session(avant.id)
        assert apres is not None
        evenements: list[Evenement] = []
        question_fermee = etat_question(avant) == "EN_COURS" and (
            apres.question_courante != avant.question_courante or etat_question(apres) != "EN_COURS"
        )
        if question_fermee:
            evenements += question_fin(connexion, avant)
        if apres.state == "TERMINEE":
            evenements.append(classement(connexion, apres, "session:fin"))
        debut = question_debut(connexion, apres)
        if debut is not None and apres.question_courante != avant.question_courante:
            evenements.append(("tous", debut))
            question = _question_courante(connexion, apres)
            self.programmer_fin(apres.id, question.position, question.duration, database_path)
        await self.publier(apres.id, evenements)

    def programmer_fin(
        self, session_id: int, position: int, duree: float, database_path: Path
    ) -> None:
        """Close question ``position`` when its server timer ends (RP06); must run in the loop."""

        async def _chrono() -> None:
            await asyncio.sleep(duree)
            connexion = connect(database_path)
            try:
                avant = SessionRepository(connexion).get_session(session_id)
                if avant is not None and SessionService(connexion).close_expired(
                    session_id, position
                ):
                    await self.publier(session_id, question_fin(connexion, avant))
            except Exception:  # pylint: disable=broad-exception-caught
                LOGGER.exception("Fin du chrono de la session %s impossible", session_id)
            finally:
                connexion.close()

        tache = asyncio.get_running_loop().create_task(_chrono())
        self._chronos.add(tache)
        tache.add_done_callback(self._chronos.discard)

    def arreter(self) -> None:
        """Cancel the pending timers (application shutdown)."""
        for tache in self._chronos:
            tache.cancel()
