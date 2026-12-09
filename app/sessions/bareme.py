"""Scoring rules of a live quiz (QM-15 RL13).

A right answer earns 500 to 1000 points, linearly with the time left; a wrong answer, a
partially right multiple-choice answer or an answer out of time earns 0.
"""

from collections.abc import Collection
from typing import Any

POINTS_MIN = 500
POINTS_MAX = 1000


def qcm_est_correct(configuration: dict[str, Any], choix: Collection[str]) -> bool:
    """A QCM answer is right only if it selects exactly the right options."""
    bonnes = {str(option["id"]) for option in configuration["options"] if option["correcte"]}
    return set(choix) == bonnes


def choix_valides(configuration: dict[str, Any], choix: list[str]) -> bool:
    """Whether a QCM answer can be scored (QM-7); otherwise it is refused, not counted wrong."""
    ids = {str(option["id"]) for option in configuration.get("options", [])}
    if not choix or len(set(choix)) != len(choix) or not set(choix) <= ids:
        return False
    return bool(configuration.get("choixMultiple", False)) or len(choix) == 1


def calculer_points(est_correcte: bool, secondes_ecoulees: float, duree: int) -> int:
    """Points for one answer given ``secondes_ecoulees`` since the question opened."""
    if not est_correcte or not 0 <= secondes_ecoulees <= duree:
        return 0
    restant = duree - secondes_ecoulees
    return round(POINTS_MIN + (POINTS_MAX - POINTS_MIN) * restant / duree)
