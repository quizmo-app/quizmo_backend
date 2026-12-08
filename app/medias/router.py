"""Routes de QM-26 : image d'une question."""

from typing import Annotated

from fastapi import APIRouter, Depends, File, Response, UploadFile
from fastapi.responses import FileResponse

from app.dependencies import InsertionsDbDep, SettingsDep, TeacherDep
from app.medias import service
from app.medias.schemas import ImageQuestion
from app.medias.storage import ImageStorage

router = APIRouter(prefix="/api", tags=["medias"])

# Connexion SQLite dont l'échec à l'ouverture devient un 503 BDD_INDISPONIBLE.
Db = InsertionsDbDep

# Un SVG ouvert directement dans le navigateur ne doit exécuter aucun script (RIMG-16) :
# document isolé (sandbox), aucune ressource chargée, type MIME jamais deviné.
ENTETES_IMAGE = {
    "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; sandbox",
    "X-Content-Type-Options": "nosniff",
}


def get_image_storage(settings: SettingsDep) -> ImageStorage:
    """Stockage des images configuré pour cette application."""
    return ImageStorage(settings.storage_dir)


ImageStorageDep = Annotated[ImageStorage, Depends(get_image_storage)]


@router.post("/questions/{id_question}/image")
def ajouter_image(
    id_question: int,
    enseignant: TeacherDep,
    db: Db,
    stockage: ImageStorageDep,
    # Facultatif pour FastAPI : l'absence est contrôlée après le 404 et le 403.
    image: Annotated[UploadFile | None, File()] = None,
) -> ImageQuestion:
    """Ajouter ou remplacer l'image d'une question (QM-26)."""
    # Un octet de plus que la limite suffit pour détecter le dépassement sans tout charger.
    contenu = image.file.read(service.TAILLE_MAX_OCTETS + 1) if image else None
    media = service.ajouter_image(db, stockage, enseignant, id_question, contenu)
    return ImageQuestion.depuis(media)


@router.delete("/questions/{id_question}/image", status_code=204)
def retirer_image(
    id_question: int, enseignant: TeacherDep, db: Db, stockage: ImageStorageDep
) -> Response:
    """Retirer l'image d'une question (QM-26)."""
    service.retirer_image(db, stockage, enseignant, id_question)
    return Response(status_code=204)


@router.get("/medias/{uuid_media}", response_class=FileResponse)
def lire_image(uuid_media: str, db: Db, stockage: ImageStorageDep) -> FileResponse:
    """Servir une image. Sans authentification : l'aperçu étudiant l'affiche, l'UUID est secret.

    Le chemin du fichier vient de la base, jamais de l'URL : un UUID inconnu ou mal formé est 404.
    """
    media, chemin = service.lire_image(db, stockage, uuid_media)
    return FileResponse(chemin, media_type=media.mime_type, headers=ENTETES_IMAGE)
