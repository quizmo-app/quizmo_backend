"""Answer checks of a live quiz (QM-15 RL13, QM-7).

The points themselves follow the quiz's barème: see ``app.quizzes.bareme.calculer_points`` (QM-24).
"""

from collections.abc import Collection
from typing import Any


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

