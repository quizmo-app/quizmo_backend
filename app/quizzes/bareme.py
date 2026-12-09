"""Scoring rules of a quiz's barème (QM-24 RB-07, RB-11 à RB-13).

Pure functions: whether a question is gradable in Noté mode, whether one answer is right, and
how many points it earns. Not yet called by a live-session route: QM-7/QM-15 (answering a
question) are not merged into ``develop`` yet.
"""

from collections.abc import Collection, Mapping
from typing import Any

POINTS_MIN_FACTOR = 0.5


def has_correct_answer(question_type: str, configuration: Mapping[str, Any]) -> bool:
    """A question is gradable in Noté mode only if it carries a correct answer (RB-07)."""
    if question_type == "QCM":
        return any(option["correcte"] for option in configuration["options"])
    if question_type == "LIBRE":
        return bool(configuration["reponsesAcceptees"])
    return True  # RELIER: the expected pairing is the correct answer


def qcm_est_correct(configuration: Mapping[str, Any], choix: Collection[str]) -> bool:
    """A QCM answer is right only if it selects exactly the correct options (RB-13: tout/rien)."""
    bonnes = {str(option["id"]) for option in configuration["options"] if option["correcte"]}
    return set(choix) == bonnes


def relier_est_correct(configuration: Mapping[str, Any], paires: Mapping[str, str]) -> bool:
    """A RELIER answer is right only if every pair matches (RB-13: tout ou rien)."""
    attendu = {paire["gauche"]: paire["droite"] for paire in configuration["paires"]}
    return paires == attendu


def libre_est_correct(configuration: Mapping[str, Any], reponse: str) -> bool:
    """A LIBRE answer is right if it matches an accepted answer (RB-13: casse ignorée)."""
    accepted = configuration["reponsesAcceptees"]
    if configuration.get("sensibleCasse", False):
        return reponse in accepted
    return reponse.casefold() in {item.casefold() for item in accepted}


def calculer_points(
    points: int, bonus_actif: bool, est_correct: bool, secondes_ecoulees: float, duree: int
) -> int:
    """Points earned for one answer (RB-11 avec bonus, RB-12 sans bonus) ; 0 si faux/hors temps."""
    if not est_correct or not 0 <= secondes_ecoulees <= duree:
        return 0
    if not bonus_actif:
        return points
    restant = duree - secondes_ecoulees
    return round(points * POINTS_MIN_FACTOR + points * (1 - POINTS_MIN_FACTOR) * restant / duree)
