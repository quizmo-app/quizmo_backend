"""Pure ranking rules of the animated leaderboard (CU3.2): no database, no HTTP."""

from collections.abc import Mapping
from dataclasses import dataclass

PODIUM = 3


@dataclass(frozen=True)
class LigneAnimee:
    """One ranked pseudo, with its rank in the previously displayed ranking."""

    rang: int
    rang_precedent: int | None
    delta_rang: int | None
    pseudo: str
    score: int


def classer(scores: Mapping[str, float]) -> list[tuple[int, str, int]]:
    """``(rang, pseudo, score)`` by score (desc), then pseudo in alphabetical order.

    Ties share the same rank (competition ranking: 1, 2, 2, 4), as in QM-40.
    """
    arrondis = {pseudo: round(score) for pseudo, score in scores.items()}
    ordre = sorted(arrondis.items(), key=lambda item: (-item[1], item[0].casefold(), item[0]))
    return [
        (1 + sum(1 for autre in arrondis.values() if autre > score), pseudo, score)
        for pseudo, score in ordre
    ]


def calculer_deltas(
    actuels: list[tuple[int, str, int]], precedents: Mapping[str, int] | None
) -> list[LigneAnimee]:
    """Add each pseudo's previous rank and ``deltaRang = rangPrecedent - rang``.

    A positive delta is a rise. Without history (A2), or for a pseudo absent from the previous
    ranking, ``rangPrecedent`` and ``deltaRang`` are ``None``.
    """
    lignes = []
    for rang, pseudo, score in actuels:
        precedent = precedents.get(pseudo) if precedents is not None else None
        lignes.append(
            LigneAnimee(
                rang=rang,
                rang_precedent=precedent,
                delta_rang=None if precedent is None else precedent - rang,
                pseudo=pseudo,
                score=score,
            )
        )
    return lignes
