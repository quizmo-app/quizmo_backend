# CLAUDE.md — Quizmo backend

Backend de **Quizmo** (SAÉ 5.01A, IUT de Montreuil) : un outil type Kahoot où l'enseignant
importe un cours PDF et y insère des quiz entre les pages.

## Stack et commandes

- Python 3.11+, **FastAPI**, gestionnaire de paquets **uv** (pas pip, pas Flask).
- `uv sync` — installer
- `QUIZMO_UTILISATEUR_DEV=enseignantA uv run fastapi dev app/main.py` — serveur sur
  http://localhost:8000 (Swagger : `/docs`)
- `uv run pytest` — tests. **Tous les tests doivent passer avant de dire qu'une tâche est finie.**
- Ajouter une dépendance : `uv add <paquet>` (jamais éditer `pyproject.toml` à la main pour ça).
- Le front (repo `quizmo_frontend`, Vite sur :5173) proxifie `/api/*` vers :8000 → toutes les routes métier sont sous `/api`.
- **Le contrat est dicté par le front déjà écrit** : branche `feature/importer-un-cours-pdf`
  (`src/api/coursApi.ts`, `src/api/http.ts`). En cas de doute, lire ce code plutôt que deviner.

## Architecture (décisions déjà prises)

Vue complète (modules, couches, données, quiz en direct) : `ARCHITECTURE.md`. La garder à jour
quand un module, une table ou une règle d'architecture change.

```
app/
  main.py            # create_app(settings), inclusion des routers
  config.py          # Settings (variables d'env QUIZMO_*)
  database.py        # schéma SQLite, connect(), transaction()
  dependencies.py    # get_settings, get_db, get_pdf_storage, get_current_teacher (JWT)
  exceptions.py      # AppError et ses sous-classes + handlers JSON
  auth/              # JWT (le login LDAP est une autre story)
  courses/           # CourseRepository (SQL), PdfStorage, records
  quizzes/ insertions/ presentations/   # QM-12, QM-13, QM-14 (équipe)
  routers/cours.py   # /api/cours : QM-11 et QM-17
  services/          # logique métier QM-11/QM-17 (cours.py, pdf.py)
  schemas.py         # modèles Pydantic QM-11/QM-17
tests/               # conftest.py : client, settings, db, headers_a/headers_b, seed_*
```

- **Base SQLite** (`app/database.py`, chemin `QUIZMO_DATABASE_PATH`, défaut `data/quizmo.db`).
  Les cours passent par `CourseRepository` (`app/courses/repository.py`), une connexion par
  requête (`Depends`). Écritures dans `with transaction(connexion):` (tout ou rien,
  `PRAGMA foreign_keys = ON`). Pas de dépôt en mémoire.
- **Auth JWT** (`get_current_teacher`, `Authorization: Bearer <jeton>` ou cookie de session ;
  l'identifiant est le `sub`). Le front n'envoie pas encore de jeton : si `QUIZMO_UTILISATEUR_DEV`
  est défini (ex. `enseignantA`), une requête **sans en-tête ni cookie** est traitée comme cet
  enseignant. Sinon (cas des tests) → 401. Dans les tests : fixtures `headers_a` / `headers_b`.
- **Stockage des PDF** : `PdfStorage`, `{QUIZMO_STORAGE_DIR}/{idCours}/v{n}.pdf` (défaut
  `storage/`, un `tmp_path` dans les tests). Jamais exposer le chemin au client. Si la base
  échoue après l'écriture d'un fichier, le fichier est supprimé.
- **Erreurs** : format de l'équipe, via une sous-classe de `AppError` (`app/exceptions.py`) :
  ```json
  { "erreur": "TITRE_MANQUANT", "message": "Veuillez saisir le titre du cours." }
  ```
  (`action` facultatif ; validation FastAPI → 400 `VALIDATION` avec `details`.) Le front affiche
  `message` : en français, destiné à l'enseignant, avec un conseil quand le cahier de recette en
  donne un. Réutiliser un code existant de l'équipe avant d'en créer un.
- **Code de l'équipe** (`app/courses/`, `quizzes/`, `insertions/`, `presentations/`, `database.py`,
  `dependencies.py`) : modifications minimales et additives ; ne pas changer le schéma SQL sans
  accord de l'équipe.
- Nommage : domaine en français (`cours`, `version`, `titre`, `nb_pages`) ; JSON en camelCase
  (`idCours`, `nbPages`) via les alias Pydantic.

## Périmètre du sprint

Les specs à respecter sont dans `docs/specs/` (résumés des cahiers de recette de l'équipe) :
- `QM-11.md` — importer un cours PDF (`POST /api/cours`)
- `QM-17.md` — lister, mettre à jour, structurer, supprimer ses cours

**Le cahier de recette fait foi.** Chaque test de recette réalisable côté back doit avoir un test
pytest équivalent, nommé d'après lui (`test_t04_titre_manquant`). Si la spec est ambiguë ou
contradictoire, on s'arrête et on demande — ne pas trancher en silence.

## Règles de travail (d'après les principes de Karpathy)

1. **Réfléchir avant de coder.** Énoncer ses hypothèses. S'il y a plusieurs interprétations,
   les présenter au lieu d'en choisir une sans le dire. Si quelque chose n'est pas clair, demander.
   Si une approche plus simple existe, le dire.
2. **La simplicité d'abord.** Le minimum de code qui résout le problème demandé. Pas de
   fonctionnalité « au cas où », pas d'abstraction pour un seul usage, pas de config inutile.
3. **Changements chirurgicaux.** Ne toucher que ce que la tâche exige. Ne pas reformater,
   renommer ou « améliorer » le code voisin. Ne nettoyer que ses propres restes.
   Chaque ligne modifiée doit se justifier par la demande.
4. **Exécution guidée par un objectif vérifiable.** Transformer la tâche en critères testables
   (écrire le test qui échoue, puis le faire passer). Pour une tâche en plusieurs étapes,
   annoncer un plan court avec une vérification par étape, et boucler jusqu'à ce qu'elle passe.

## Versions et branches (Git Flow, détail dans le README)

Version publiée : **1.0.1** (tag `v1.0.1`, Release GitHub). `develop` : `1.1.0.dev0`.

### Branches
- `feature/qm-XX-…` et `fix/qm-XX-…` partent de `develop`, et leur PR vise `develop`.
- `release/X.Y.Z` part de `develop`. Pendant la recette, elle ne reçoit **que des correctifs**, jamais de feature :
  - un bug trouvé en recette se corrige sur `fix/qm-XX-…` partie de la release ;
  - la PR de ce correctif vise `release/X.Y.Z`, pas `develop`.
- `hotfix/X.Y.Z` part de `main` (bug en production, version `X.Y.(Z+1)`).
- Une release ou un hotfix se merge dans `main` **et** dans `develop`.
- Tous les merges passent par une PR, avec un commit de merge (`gh pr merge --merge`), jamais de squash. On attend que la CI « Lint and test » passe.

### Numéro de version
- Le numéro `MAJEUR.MINEUR.CORRECTIF` est écrit à **trois** endroits, à changer ensemble :
  - `pyproject.toml` (`version`) ;
  - `app/main.py` (`FastAPI(version=…)`, servi dans `/openapi.json`) ;
  - l'entrée `quizmo-backend` de `uv.lock`.
- `tests/test_version.py` vérifie que `pyproject.toml` et `app/main.py` concordent.
- Le numéro est écrit en dur parce que l'image Docker (`uv sync --no-install-project`) ne peut pas le lire avec `importlib.metadata`.
- Ne jamais l'écrire ailleurs.
- Pour `uv.lock`, modifier la seule ligne `version` de l'entrée, puis lancer `uv lock --check`. Un `uv lock` lancé avec un uv local plus ancien réécrit `revision = 5` en `revision = 3` : il faut alors remettre `revision = 5`.
- Sur `develop`, la version porte le suffixe `.dev0` (PEP 440, équivalent du `-SNAPSHOT` Maven). Après la release `X.Y.Z`, `develop` passe en `X.(Y+1).0.dev0`.
- Choix du numéro :
  - `MAJEUR` : un changement incompatible du contrat d'API pour le front ;
  - `MINEUR` : de nouvelles fonctionnalités ;
  - `CORRECTIF` : des correctifs seulement (hotfix).

### Procédure de release (telle que faite pour la 1.0.0)
1. Créer `release/X.Y.Z` depuis `develop` et passer la version à `X.Y.Z` (commit `chore(release): version X.Y.Z`). Pousser la branche, puis faire la recette dessus.
2. Une fois la recette finie, ouvrir la PR `release/X.Y.Z` → `main` et la merger quand la CI passe.
3. Poser le tag annoté sur ce merge : `git tag -a vX.Y.Z origin/main -m "Version X.Y.Z"`, puis `git push origin vX.Y.Z`. Le tag déclenche la publication de l'image Docker `X.Y.Z`.
4. Créer la Release GitHub à partir du tag (`gh release create vX.Y.Z --verify-tag --latest`). Ses notes contiennent :
   - les fonctionnalités ;
   - les correctifs de recette, avec leurs tickets ;
   - les limites connues.
5. Ouvrir la PR `release/X.Y.Z` → `develop`, qui reporte les correctifs de recette, et la merger.
6. Sur `chore/version-X.(Y+1).0.dev0`, partie de `develop`, passer `develop` en `X.(Y+1).0.dev0` et ouvrir une PR vers `develop`.

Un hotfix suit les étapes 2 à 5 depuis `hotfix/X.Y.Z`, puis `develop` garde son `.dev0`.
Tags et Releases : uniquement sur `main`, et seulement quand on le demande.

## À ne pas faire

- Pas de Flask, pas de SQLAlchemy/PostgreSQL tant que l'équipe ne l'a pas décidé (SQLite brut).
- Pas de commit/push sans qu'on le demande. Une branche par ticket, PR vers `develop`, jamais de
  push direct sur `develop` ni sur `main`.
- Ne jamais committer de PDF de test lourds (> 1 Mo) : les générer dans les tests.
