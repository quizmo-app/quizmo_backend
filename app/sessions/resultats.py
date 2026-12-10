"""Aggregation of one question's live answers into QM-21 results (RR-01 à RR-10).

Percentages of a répartition are computed over the answers received (RR-02: « calculés sur
les réponses reçues »); ``taux_reussite`` is computed over every participant (RR-03/RR-04),
since a non-respondent counts as a wrong, late answer.
"""

from collections import Counter
from typing import Any

from app.sessions.repository import ReponseRecord

TOP_LIBRE = 10


def _pourcentage(nombre: int, total: int) -> int:
    return round(100 * nombre / total) if total else 0


def repartition_qcm(
    configuration: dict[str, Any], reponses: list[ReponseRecord], masquer: bool
) -> list[dict[str, Any]]:
    """One line per option: how many participants selected it (RR-01, RR-02)."""
    total = len(reponses)
    compteur: Counter[str] = Counter()
    for reponse in reponses:
        for option_id in reponse.contenu or []:
            compteur[str(option_id)] += 1
    return [
        {
            "id_option": str(option["id"]),
            "libelle": option["libelle"],
            "nombre": compteur[str(option["id"])],
            "pourcentage": _pourcentage(compteur[str(option["id"])], total),
            "correcte": None if masquer else bool(option["correcte"]),
        }
        for option in configuration["options"]
    ]


def repartition_relier(
    configuration: dict[str, Any], reponses: list[ReponseRecord]
) -> list[dict[str, Any]]:
    """One line per expected pair: the percentage of answers that matched it right (RR-08)."""
    total = len(reponses)
    lignes = []
    for paire in configuration["paires"]:
        gauche, droite = paire["gauche"], paire["droite"]
        nombre = sum(1 for reponse in reponses if (reponse.contenu or {}).get(gauche) == droite)
        lignes.append(
            {"gauche": gauche, "droite": droite, "pourcentage": _pourcentage(nombre, total)}
        )
    return lignes


def repartition_libre(
    configuration: dict[str, Any], reponses: list[ReponseRecord], masquer: bool
) -> list[dict[str, Any]]:
    """Top 10 distinct answers (case-grouped unless ``sensibleCasse``) then « Autres » (RR-09)."""
    sensible_casse = bool(configuration.get("sensibleCasse", False))
    accepted = configuration.get("reponsesAcceptees", [])
    accepted_norm = set(accepted) if sensible_casse else {item.casefold() for item in accepted}

    groupes: dict[str, list[str]] = {}
    for reponse in reponses:
        texte = str(reponse.contenu or "").strip()
        if not texte:
            continue
        cle = texte if sensible_casse else texte.casefold()
        groupes.setdefault(cle, []).append(texte)

    total = len(reponses)
    lignes = [
        {
            "reponse": valeurs[0],
            "nombre": len(valeurs),
            "correcte": None if masquer else cle in accepted_norm,
        }
        for cle, valeurs in groupes.items()
    ]
    lignes.sort(key=lambda ligne: int(ligne["nombre"]), reverse=True)

    top, reste = lignes[:TOP_LIBRE], lignes[TOP_LIBRE:]
    resultat = [
        {**ligne, "pourcentage": _pourcentage(int(ligne["nombre"]), total)} for ligne in top
    ]
    if reste:
        nombre_autres = sum(int(ligne["nombre"]) for ligne in reste)
        resultat.append(
            {
                "reponse": "Autres",
                "nombre": nombre_autres,
                "pourcentage": _pourcentage(nombre_autres, total),
                "correcte": None,
            }
        )
    return resultat


def taux_reussite(reponses: list[ReponseRecord], total_participants: int) -> int:
    """Percentage of every participant (not just respondents) who answered right (RR-03/04)."""
    bonnes = sum(1 for reponse in reponses if reponse.est_correcte)
    return _pourcentage(bonnes, total_participants)


def temps_moyen(reponses: list[ReponseRecord]) -> float | None:
    """Average time (seconds) of correct answers, or ``None`` if there are none (RR-03/04)."""
    temps = [
        reponse.secondes_ecoulees
        for reponse in reponses
        if reponse.est_correcte and reponse.secondes_ecoulees is not None
    ]
    return round(sum(temps) / len(temps), 1) if temps else None
