"""Modèles JSON de QM-26."""

from app.medias.repository import MediaRecord
from app.schemas_common import ApiModel


class ImageQuestion(ApiModel):
    """Image d'une question : ``{idMedia, urlRelative}``."""

    id_media: int
    url_relative: str

    @classmethod
    def depuis(cls, media: MediaRecord) -> "ImageQuestion":
        """URL relative servie par ``GET /api/medias/{uuid}`` : ni domaine ni chemin disque."""
        return cls(id_media=media.id, url_relative=f"/api/medias/{media.uuid}")
