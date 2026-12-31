"""Pydantic models of the CU1.1 login contract (JSON in camelCase)."""

from pydantic import StrictStr

from app.schemas_common import ApiModel, ValidationDetail, required_detail


class LoginRequest(ApiModel):
    """Body of ``POST /api/auth/login``."""

    identifiant: StrictStr | None = None
    mot_de_passe: StrictStr | None = None

    def valider(self) -> list[ValidationDetail]:
        """Both fields are mandatory (400 « champs manquants »)."""
        details = []
        if self.identifiant is None or not self.identifiant.strip():
            details.append(required_detail("identifiant"))
        if not self.mot_de_passe:  # an empty password would be an anonymous LDAP bind
            details.append(required_detail("motDePasse"))
        return details


class EnseignantConnecte(ApiModel):
    """The teacher the token belongs to."""

    id: str
    nom: str


class LoginResponse(ApiModel):
    """Session opened by a successful login."""

    jeton_session: str
    expire_a: str
    enseignant: EnseignantConnecte
