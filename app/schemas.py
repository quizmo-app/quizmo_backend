from app.schemas_common import ApiModel


class CoursImporte(ApiModel):
    """Réponse 201 de l'import (lue par le front : idCours, idVersion, nbPages)."""

    id_cours: int
    id_version: int
    nb_pages: int


class CoursResume(ApiModel):
    """Une ligne du tableau de bord de l'enseignant."""

    id_cours: int
    titre: str
    version: int
    nb_pages: int
    nb_quiz: int


class InsertionCours(ApiModel):
    """Un quiz ou un leaderboard placé après une page de la version courante."""

    id_insertion: int
    type: str
    id_quiz: int | None = None
    id_leaderboard: int | None = None
    titre: str
    apres_page: int
    ordre: int


class CoursDetail(ApiModel):
    """Un cours, sa version courante et ses insertions (QM-17)."""

    id_cours: int
    titre: str
    version: int
    id_version: int
    nb_pages: int
    origine: str
    id_version_source: int | None = None
    insertions: list[InsertionCours]


class Alerte(ApiModel):
    """Insertion déplacée sur la dernière page : la nouvelle version a moins de pages."""

    id_insertion: int
    type: str
    id_quiz: int | None = None
    id_leaderboard: int | None = None
    titre: str
    apres_page_avant: int
    apres_page: int


class NouvelleVersion(CoursDetail):
    """Réponse de POST /api/cours/{id}/versions."""

    alertes: list[Alerte]


class VersionCours(ApiModel):
    """Une version conservée dans l'historique d'un cours (QM-29)."""

    id_version: int
    version: int
    nb_pages: int
    est_courante: bool
    origine: str
    id_version_source: int | None = None
    nb_quiz: int
    date_creation: str


class PositionInsertion(ApiModel):
    """Un élément du corps de PUT /api/cours/{id}/structure."""

    id_insertion: int
    apres_page: int
    # Facultatif : rang parmi les insertions de la même page (1, 2, …). Absent : l'ordre
    # actuel est gardé, et une insertion qui change de page passe en dernier.
    ordre: int | None = None
