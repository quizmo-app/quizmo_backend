"""Fichiers des images sur le volume du serveur : ``{root}/medias/{uuid}``."""

import os
from contextlib import suppress
from pathlib import Path


class ImageStorage:
    """Écrit, lit et supprime les fichiers d'images, nommés par un UUID."""

    def __init__(self, root: Path) -> None:
        self._dossier = root / "medias"

    def chemin(self, id_fichier: str) -> Path:
        """Emplacement du fichier ; jamais exposé au client."""
        return self._dossier / id_fichier

    def enregistrer(self, id_fichier: str, contenu: bytes) -> None:
        """Écrit le fichier de façon atomique (fichier temporaire puis renommage)."""
        chemin = self.chemin(id_fichier)
        chemin.parent.mkdir(parents=True, exist_ok=True)
        temporaire = chemin.with_suffix(".tmp")
        temporaire.write_bytes(contenu)
        os.replace(temporaire, chemin)

    def supprimer(self, id_fichier: str) -> None:
        """Supprime le fichier et un éventuel temporaire laissé par une écriture interrompue."""
        chemin = self.chemin(id_fichier)
        for fichier in (chemin, chemin.with_suffix(".tmp")):
            with suppress(OSError):
                fichier.unlink(missing_ok=True)
