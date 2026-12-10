# Quizmo Backend

API backend du projet **Quizmo** développée avec [FastAPI](https://fastapi.tiangolo.com/) et gérée avec [uv](https://docs.astral.sh/uv/).

L'organisation du code, le modèle de données et le fonctionnement du quiz en direct sont décrits
dans [ARCHITECTURE.md](ARCHITECTURE.md).

## Prérequis

- Python 3.11+
- `uv`

## Installation

```bash
uv sync
```

## Lancer le serveur de développement

```bash
uv run fastapi dev app/main.py
# ou
uv run uvicorn app.main:app --reload
```

L'API sera accessible sur `http://localhost:8000` (documentation interactive Swagger sur `http://localhost:8000/docs`).

### Avec le front (enseignant de démonstration)

La connexion (CU1.1) n'existe pas encore : sans jeton ni cookie de session, toutes les routes `/api` répondent
`401 NON_AUTHENTIFIE` (« Session absente ou expirée »). Pour tester avec le front, lancez le serveur avec la
variable `QUIZMO_UTILISATEUR_DEV` : une requête sans en-tête `Authorization` ni cookie est alors traitée comme
cet enseignant.

```bash
# macOS / Linux (sur la même ligne, ou avec export)
QUIZMO_UTILISATEUR_DEV=enseignantA uv run fastapi dev app/main.py
```

```powershell
# Windows (PowerShell)
$env:QUIZMO_UTILISATEUR_DEV="enseignantA"
uv run fastapi dev app/main.py
```

Vérification : `curl http://localhost:8000/api/auth/me` doit renvoyer `{"idEnseignant":"enseignantA"}`.
Si le front reçoit encore un 401, supprimez les cookies `session` / `access_token` de `localhost`
(ils désactivent l'enseignant de démonstration).

La variable n'est lue qu'au démarrage et n'est définie dans aucun fichier du dépôt : ne l'utilisez qu'en
développement (les tests, eux, attendent un 401 sans jeton).

## Lancer les tests

```bash
uv run pytest
```

## Versions et branches (Git Flow)

### Numéro de version

Le back suit `MAJEUR.MINEUR.CORRECTIF` (par exemple `1.2.1`) :

- **MAJEUR** : changement important du produit, qui oblige à se le réapproprier ;
- **MINEUR** : nouvelle fonctionnalité, sans changer celles qui existent ;
- **CORRECTIF** : correction d'un bug d'une version en production ou en recette.

Sur `develop`, la version porte le suffixe `.dev0` (par exemple `1.1.0.dev0`) : c'est l'équivalent
Python (PEP 440) du `-SNAPSHOT` de Maven, une version encore en développement. Seules les branches
`release/*` et `hotfix/*` portent une version sans suffixe.

La version est écrite dans `pyproject.toml` (la référence) et répétée dans `app/main.py`, car l'image
Docker n'installe pas le projet. `tests/test_version.py` échoue si les deux diffèrent ; après un
changement de version, lancer `uv lock` pour mettre `uv.lock` à jour.

### Branches

| Branche | Part de | Contient | Mergée dans |
|---|---|---|---|
| `main` | | la version en production, une seule par tag | |
| `develop` | `main` | le développement en cours | |
| `feature/qm-XX-description` | `develop` | une fonctionnalité (un ticket) | `develop`, par PR |
| `release/X.Y.Z` | `develop` | la version en recette, **uniquement des correctifs** | `main` et `develop` |
| `hotfix/X.Y.Z` | `main` (le tag en production) | un correctif urgent de production | `main` et `develop` |
| `support/X.Y.x` | un tag ancien | les correctifs d'une ancienne version encore maintenue | |

Un correctif hors recette et hors production (bug trouvé sur `develop`) se fait comme une feature,
sur une branche `fix/qm-XX-description`.

Aucun push direct sur `main` ni sur `develop` : tout passe par une pull request dont la CI
(`Lint and test`) est verte. Merger en « merge commit », sans squash, pour garder l'historique des
branches.

### Tags

Chaque mise en production est marquée par un tag annoté `vX.Y.Z`, posé **sur `main` uniquement**,
après le merge de la release ou du hotfix. La CI (`docker-publish.yml`) construit alors l'image
Docker `X.Y.Z` (et `X.Y`).

```bash
git switch main && git pull
git tag -a v1.0.0 -m "Version 1.0.0"
git push origin v1.0.0
```

### Livrer une version

1. Créer `release/X.Y.Z` depuis `develop` et y passer la version à `X.Y.Z` (`pyproject.toml`,
   `app/main.py`, puis `uv lock`).
2. La recette teste cette branche ; ses corrections sont faites sur la branche `release` et
   reportées dans `develop`.
3. Recette validée : PR `release/X.Y.Z` vers `main`, puis tag `vX.Y.Z` sur `main`.
4. Merger `release/X.Y.Z` dans `develop`, y passer la version suivante en `.dev0`
   (par exemple `X.(Y+1).0.dev0`), puis supprimer la branche `release`.

Un hotfix suit le même chemin depuis `main` : `hotfix/X.Y.(Z+1)`, PR vers `main`, tag, merge dans
`develop` (et dans les branches `release` ou `feature` en cours qui en ont besoin).
