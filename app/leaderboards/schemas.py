"""Pydantic models of the CU3.3 leaderboard contract (JSON in camelCase)."""

from pydantic import Field, StrictInt, StrictStr

from app.schemas_common import ApiModel, ValidationDetail, required_detail


class QuizLieInput(ApiModel):
    """One quiz aggregated by the leaderboard."""

    id_quiz: StrictInt
    coefficient: float = Field(strict=True, allow_inf_nan=False)


class LeaderboardUpdateRequest(ApiModel):
    """Body of ``PUT /api/leaderboards/{id}``: the new name and the full list of quizzes."""

    nom: StrictStr | None = None
    quiz_lies: list[QuizLieInput] | None = None

    def valider(self) -> list[ValidationDetail]:
        """Business rules on the body: name not blank, coefficients above 0, no duplicate."""
        details: list[ValidationDetail] = []
        if self.nom is None or not self.nom.strip():
            details.append(required_detail("nom"))
        if self.quiz_lies is None:
            details.append(required_detail("quizLies"))
            return details
        seen: set[int] = set()
        for index, lien in enumerate(self.quiz_lies):
            if lien.coefficient <= 0:
                details.append(
                    ValidationDetail(
                        champ=f"quizLies[{index}].coefficient",
                        code="COEFFICIENT_INVALIDE",
                        message="Le coefficient doit être supérieur à 0",
                    )
                )
            if lien.id_quiz in seen:
                details.append(
                    ValidationDetail(
                        champ=f"quizLies[{index}].idQuiz",
                        code="QUIZ_EN_DOUBLE",
                        message="Ce quiz est déjà dans le leaderboard",
                    )
                )
            seen.add(lien.id_quiz)
        return details


class QuizLieResponse(ApiModel):
    """A quiz of the leaderboard, with its title for display."""

    id_quiz: int
    titre: str
    coefficient: float


class LeaderboardResponse(ApiModel):
    """A leaderboard and the quizzes it aggregates."""

    id_leaderboard: int
    id_cours: int
    nom: str
    quiz_lies: list[QuizLieResponse]


class LigneAnimeeResponse(ApiModel):
    """One line of the animated ranking (CU3.2); ``deltaRang`` > 0 is a rise."""

    rang: int
    rang_precedent: int | None
    delta_rang: int | None
    pseudo: str
    score: int


class ClassementAnimeResponse(ApiModel):
    """``GET /api/leaderboards/{id}/affichage``: the podium (top 3) and every line."""

    nom: str
    date_maj: str | None
    podium: list[LigneAnimeeResponse]
    lignes: list[LigneAnimeeResponse]
