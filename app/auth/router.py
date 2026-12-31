"""Authentication routes: LDAP login and logout (CU1.1), current teacher."""

from fastapi import APIRouter, Request, Response

from app.auth.schemas import LoginRequest, LoginResponse
from app.auth.service import AuthService
from app.dependencies import (
    COOKIE_NAMES,
    DbDep,
    LdapClientDep,
    SettingsDep,
    TeacherDep,
    find_token,
)
from app.schemas_common import ApiModel

router = APIRouter(prefix="/api/auth", tags=["auth"])


class CurrentTeacherResponse(ApiModel):
    """Identity of the authenticated teacher."""

    id_enseignant: str


@router.get("/me", response_model=CurrentTeacherResponse)
def read_current_teacher(teacher: TeacherDep) -> CurrentTeacherResponse:
    """Return the teacher identified by the Bearer token or the session cookie."""
    return CurrentTeacherResponse(id_enseignant=teacher)


@router.post("/login", response_model=LoginResponse, response_model_by_alias=True)
def login(
    payload: LoginRequest, db: DbDep, settings: SettingsDep, ldap: LdapClientDep
) -> LoginResponse:
    """Connexion avec l'identifiant et le mot de passe de l'annuaire LDAP de l'IUT (CU1.1).

    Renvoie ``{jetonSession, expireA, enseignant: {id, nom}}`` ; le jeton s'envoie ensuite en
    ``Authorization: Bearer``. Aucun mot de passe n'est stocké.
    """
    return AuthService(db, settings, ldap).authentifier(payload)


@router.post("/logout", status_code=204)
def logout(request: Request, db: DbDep, settings: SettingsDep, ldap: LdapClientDep) -> Response:
    """Revoke the current token (Bearer or cookie) and clear the session cookies."""
    AuthService(db, settings, ldap).deconnecter(find_token(request))
    response = Response(status_code=204)
    for name in COOKIE_NAMES:
        response.delete_cookie(name, httponly=True, samesite="lax")
    return response
