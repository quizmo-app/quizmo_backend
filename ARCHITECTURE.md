# Architecture du back Quizmo

Ce document décrit comment le back est organisé et pourquoi. Pour installer et lancer le projet,
voir le [README](README.md) ; pour les branches et les versions, sa section « Versions et
branches ».

## Vue d'ensemble

Quizmo est un outil de type Kahoot : l'enseignant importe un cours PDF, y insère des quiz entre
les pages, présente le cours en classe et lance les quiz en direct ; les étudiants répondent depuis
leur téléphone.

Le back est une API **FastAPI** (Python 3.11+, paquets gérés par **uv**) :

- **REST** sous `/api/...` pour tout ce que fait l'enseignant (cours, quiz, présentation, séances)
  et pour le classement vu par l'étudiant ;
- **WebSocket** `/api/sessions/{id}/ws` pour le quiz en direct (questions, réponses, chrono,
  classement) ;
- **SQLite** pour les données, un **dossier de stockage** pour les fichiers (PDF, images).

```mermaid
flowchart LR
    prof[Front enseignant] -- REST /api --> api[FastAPI]
    prof -- WebSocket --> ws[Séance en direct]
    etu[Front étudiant] -- WebSocket ?jeton= --> ws
    etu -- REST classement --> api
    api --> db[(SQLite<br/>data/quizmo.db)]
    ws --> db
    api --> fs[[Stockage<br/>storage/]]
```

Le front (dépôt `quizmo_frontend`, Vite sur `:5173`) proxifie `/api/*` vers ce back (`:8000`),
WebSocket compris.

## Organisation du code

```
app/
  main.py             create_app(settings) : middlewares, gestion des erreurs, routers
  config.py           Settings, lus dans les variables d'environnement QUIZMO_*
  database.py         schéma SQLite (SCHEMA), connect(), transaction()
  dependencies.py     dépendances FastAPI : settings, connexion, stockage, enseignant connecté
  exceptions.py       AppError et ses sous-classes, traduction en réponses JSON
  schemas_common.py   ApiModel : modèle Pydantic de base (JSON en camelCase)

  auth/               /api/auth : enseignant connecté (JWT), déconnexion
  routers/cours.py    /api/cours : import, liste, versions, structure, suppression (QM-11, QM-16, QM-17)
  services/           logique des cours (cours.py) et contrôle des PDF (pdf.py)
  schemas.py          modèles Pydantic des cours
  courses/            CourseRepository (SQL), PdfStorage (fichiers PDF), records
  quizzes/            quiz, questions, duplication, barème (QM-12, CU1.7, QM-24, QM-30)
  insertions/         placer un quiz dans une version du cours (QM-13)
  presentations/      présenter le cours, lancer/clôturer un quiz, servir les pages (QM-14, QM-15)
  medias/             images des questions (QM-26)
  sessions/           séances de quiz en direct, WebSocket, classement, résultats (QM-7, QM-15, QM-21, QM-40)
  leaderboards/       leaderboards cumulés : créer (QM-33), modifier, supprimer (QM-37), afficher en animé (QM-35)

tests/                pytest : un fichier par ticket (test_qm24_bareme_quiz.py...), plus unit/ et integration/
docs/specs/           résumés des cahiers de recette
docs/recettes/        cahiers de recette (PDF) et résultats de recette
e2e/                  recette de bout en bout (Playwright) et captures
```

### Les couches d'un module

Chaque module métier est découpé de la même façon :

| Fichier | Rôle | Ne fait pas |
|---|---|---|
| `router.py` | déclare les routes, lit les paramètres, injecte les dépendances (`Depends`) | aucune règle métier, aucun SQL |
| `schemas.py` | modèles Pydantic d'entrée et de sortie, validation des champs | |
| `service.py` | règles métier (droits, états, validations croisées), transactions | aucun SQL brut |
| `repository.py` | requêtes SQL, renvoie des `*Record` (dataclasses figées) | aucune règle métier |

Les fonctions de calcul pures (sans base ni HTTP) sont à part, pour être testées seules :
`quizzes/bareme.py` (points, exactitude d'une réponse), `sessions/bareme.py` (validité d'une
réponse en direct), `sessions/resultats.py` (statistiques d'une question), `services/pdf.py`.

Les cours (QM-11, QM-17) ont été écrits avant ce découpage : leur router est dans
`routers/cours.py`, leur logique dans `services/cours.py`, leurs modèles dans `schemas.py`, et leur
accès aux données dans `courses/`. Le rôle de chaque partie est le même.

## Données

### Base SQLite

Le schéma est écrit en SQL dans `app/database.py` et créé au démarrage (`init_db`). Il n'y a pas
d'ORM ni d'outil de migration : changer le schéma demande l'accord de l'équipe.

```mermaid
erDiagram
    courses ||--o{ course_versions : "versions du PDF"
    courses ||--o{ quizzes : contient
    courses ||--o{ presentations : "est présenté"
    course_versions ||--o{ insertions : "place des quiz"
    quizzes ||--o{ insertions : "placé dans"
    courses ||--o{ leaderboards : contient
    leaderboards ||--o{ leaderboard_quizzes : cumule
    quizzes ||--o{ leaderboard_quizzes : "compte dans"
    leaderboards ||--o| leaderboard_affichages : "dernier affiché"
    quizzes ||--o{ questions : contient
    questions ||--o| question_medias : "a une image"
    medias ||--o{ question_medias : "partagé par"
    quizzes ||--o{ quiz_sessions : "joué en séance"
    quiz_sessions ||--o{ participants : rejoint
    participants ||--o{ reponses : envoie
    questions ||--o{ reponses : reçoit
```

Points à connaître :

- **Versions de cours** : chaque import de PDF crée une ligne de `course_versions` ; une seule est
  active. Chaque page a une empreinte (`page_fingerprints`), qui permet de garder les quiz à la bonne
  page quand on importe une nouvelle version (QM-16) ou qu'on en restaure une ancienne.
- **Insertions** : un quiz est placé `apres_page` N (de 1 au nombre de pages) d'une version, avec un
  `ordre` s'il y en a plusieurs après la même page. La présentation les joue dans cet ordre ;
  `PUT /api/cours/{id}/structure` accepte un `ordre` facultatif par emplacement pour le choisir
  (sans `ordre`, l'ordre actuel est gardé et un emplacement qui change de page passe en dernier).
  `DELETE /api/cours/{id}/insertions/{idInsertion}` retire un emplacement de la version courante
  sans supprimer le quiz : il reste dans le cours (`apresPage` nul dans `GET /api/cours/{id}/quiz`)
  et peut être réinséré (QM-13). La page est renumérotée ; mêmes contrôles 404/403/409 que la structure.
- **Questions** : `type` (`QCM`, `LIBRE`, `RELIER`) et `configuration` en JSON (options et bonnes
  réponses, réponses acceptées, paires). Les points de la question sont dans `points`, le mode
  (`NOTE` ou `SONDAGE`) et le bonus de rapidité dans `quizzes`.
- **Une seule activité à la fois** : un cours n'a qu'une présentation non terminée, et un quiz
  qu'une séance active (`SALLE_ATTENTE` ou `EN_COURS`). Des index uniques partiels l'imposent dans
  la base.
- **Leaderboards** : un leaderboard appartient à un cours et cumule des quiz de l'enseignant
  (`leaderboard_quizzes`, avec un `coefficient` > 0), d'un ou de plusieurs de ses cours.
  `POST /api/leaderboards` le crée dans un cours de l'enseignant (`idCours`), avec ses quiz
  (coefficient 1 par défaut, liste vide permise).
  `PUT /api/leaderboards/{id}` remplace son nom et toute sa liste de quiz ; une liste vide garde
  un classement vide. `DELETE /api/leaderboards/{id}` le supprime avec ses liens et ses
  emplacements dans le cours (409 si le cours est présenté) ; les quiz et leurs résultats restent.
  `GET /api/leaderboards/{id}/affichage` (CU3.2) cumule, par pseudo, les points de la dernière
  séance de chaque quiz (ni annulée, ni sans question fermée, pas en Sondage) multipliés par son
  coefficient. `leaderboard_affichages` mémorise le dernier classement et celui d'avant : tant que
  le classement ne change pas, tous les écrans reçoivent le même `rangPrecedent`. Lecture par
  l'enseignant du cours ou par un étudiant d'une séance d'un de ses quiz (jeton de participant).
- **Réponses** : les points sont calculés et enregistrés au moment de la réponse ; modifier le
  barème ensuite ne change pas les scores d'une séance déjà jouée.

### Connexions et transactions

- Une connexion SQLite par requête (`get_db`), fermée à la fin de la requête.
- `PRAGMA foreign_keys = ON` : les suppressions en cascade sont faites par la base.
- Toute écriture se fait dans `with transaction(connexion):` : tout ou rien.

### Fichiers

Les fichiers sont dans `QUIZMO_STORAGE_DIR` (défaut `storage/`), jamais en base :

- PDF : `{storage}/{idCours}/v{n}.pdf` (`PdfStorage`). Une page est servie seule, en PDF, par
  `GET /api/cours/{id}/versions/{n}/pages/{page}`.
- Images des questions : `{storage}/medias/{uuid}`, servies par `GET /api/medias/{uuid}`. Une image
  peut être partagée par plusieurs questions (quiz dupliqué) ; son fichier n'est supprimé que
  lorsque plus aucune question ne l'utilise.

Le chemin d'un fichier n'est jamais renvoyé au client. Si l'écriture en base échoue après celle
d'un fichier, le fichier est supprimé.

## Authentification et droits

- **Enseignant** : JWT (`HS256`, clé `QUIZMO_SECRET_KEY`), envoyé en `Authorization: Bearer` ou
  dans un cookie (`access_token` ou `session`). L'identifiant de l'enseignant est le `sub` du jeton.
  La connexion LDAP (qui délivre le jeton) n'est pas encore faite.
- **Mode développement** : si `QUIZMO_UTILISATEUR_DEV` est défini, une requête sans en-tête ni
  cookie est traitée comme cet enseignant. Les tests ne le définissent pas.
- **Étudiant** : pas de compte. À l'arrivée dans une séance, il reçoit un jeton opaque
  (`participants.jeton`), envoyé en `Authorization: Bearer` (classement) ou en `?jeton=`
  (WebSocket).
- **Droits** : un enseignant n'accède qu'à ses cours et à ce qu'ils contiennent. L'ordre des
  contrôles est toujours le même : 401 (pas connecté), 404 (n'existe pas), 403 (pas à lui), puis
  409 (cours verrouillé), avant la validation du corps (400). Pour les cours, ces contrôles sont une
  dépendance de route (`COURS_MODIFIABLE`).
- **Cours verrouillé** : pendant qu'un cours est présenté, ses quiz et sa structure ne peuvent pas
  être modifiés (409 `COURS_VERROUILLE`).

## Erreurs

Toute erreur métier est une sous-classe de `AppError` (`app/exceptions.py`), qui porte son statut
HTTP, son code et son message. Elles sont toutes renvoyées au même format :

```json
{ "erreur": "COURS_VERROUILLE", "message": "Ce cours est en cours de présentation. …", "action": "…" }
```

- `message` est en français et s'adresse à l'enseignant : le front l'affiche tel quel.
- `action` (facultatif) dit quoi faire.
- Une erreur de validation FastAPI devient un 400 `VALIDATION`, avec la liste des champs en
  erreur dans `details`.

Avant de créer un code d'erreur, réutiliser celui qui existe pour la même situation : le front
traduit les codes.

## Quiz en direct

Le déroulé d'un quiz en classe :

1. L'enseignant lance le quiz depuis la présentation (`POST .../presentation/quiz/lancer`) : une
   séance est créée en `SALLE_ATTENTE`, avec un code d'accès.
2. Les étudiants rejoignent la séance et ouvrent le WebSocket avec leur jeton (la route pour
   rejoindre n'existe pas encore, voir « Limites connues »).
3. L'enseignant démarre la séance, puis chaque question (`.../questions/{id}/demarrer`).
4. Les étudiants répondent par le WebSocket (`reponse:envoyer`) ; le back vérifie la réponse,
   calcule les points avec le barème du quiz et les enregistre.
5. La question se ferme à la fin du chrono ou sur « Clore maintenant » ; le back envoie la
   correction et le classement.
6. Après la dernière question, la séance passe en `TERMINEE` (`session:fin`), puis l'enseignant
   revient au cours (`.../presentation/quiz/cloturer`).

```mermaid
stateDiagram-v2
    [*] --> SALLE_ATTENTE : lancer
    SALLE_ATTENTE --> EN_COURS : démarrer
    SALLE_ATTENTE --> ANNULEE : annuler
    EN_COURS --> TERMINEE : après la dernière question
```

Le WebSocket envoie des messages `{"type": "...", "donnees": {...}}` : `question:debut`,
`compteur:maj`, `question:fin`, `classement:maj`, `session:fin`, et répond `reponse:accuseReception`
ou `reponse:refusee` à un étudiant.

Règles importantes :

- **L'horloge est celle du serveur.** L'heure d'ouverture de la question est enregistrée en base
  (`question_ouverte_le`) ; le temps écoulé, donc les points et le refus d'une réponse tardive,
  sont calculés par le serveur, jamais avec l'heure envoyée par le téléphone.
- **Reconnexion** : à chaque connexion, le back renvoie la question en cours avec le temps qui
  reste.
- **Un seul processus serveur.** Les connexions WebSocket et les chronos des questions sont gardés
  en mémoire, dans le `Diffuseur` (`sessions/direct.py`, rangé dans `app.state`). Lancer plusieurs
  workers uvicorn ferait perdre des messages et des fins de chrono.

## Configuration

| Variable | Rôle | Défaut |
|---|---|---|
| `QUIZMO_SECRET_KEY` | clé de signature des JWT (32 caractères minimum) | clé aléatoire à chaque démarrage |
| `QUIZMO_DATABASE_PATH` | fichier SQLite | `data/quizmo.db` |
| `QUIZMO_STORAGE_DIR` | dossier des PDF et des images | `storage/` |
| `QUIZMO_UTILISATEUR_DEV` | enseignant de démonstration (développement uniquement) | aucun |

Les origines autorisées par CORS sont celles du front de développement (`http://localhost:5173`).

## Tests

- `uv run pytest` lance tous les tests ; ils doivent tous passer avant de merger.
- Chaque test de recette réalisable côté back a un test pytest qui porte son identifiant
  (`test_rb11_...`, `test_r17_03_...`).
- Chaque test utilise sa propre base et son propre dossier de stockage, dans un dossier temporaire
  (fixtures de `tests/conftest.py` : `client`, `db`, `headers_a`, `headers_b`, `seed_course`...).
- Le quiz en direct est testé avec de vraies connexions WebSocket (`TestClient.websocket_connect`).

## Déploiement

`Dockerfile` en deux étapes : installation des dépendances avec uv, puis image d'exécution sans
outils de build, qui lance `uvicorn app.main:app` sur le port 8000 avec un utilisateur non root et
un contrôle de santé sur `/health`. La CI publie une image Docker pour `main`, `develop` et chaque
tag `vX.Y.Z` (`.github/workflows/docker-publish.yml`) et lance les tests sur chaque pull request
(`lint-and-test.yml`).

## Limites connues

- Pas encore de route pour qu'un étudiant rejoigne une séance : les participants ne sont créés
  que par les tests (`SessionRepository.add_participant`).
- Pas encore de connexion LDAP : en développement, l'enseignant vient de `QUIZMO_UTILISATEUR_DEV`.
- SQLite et l'état en mémoire du direct limitent le back à un seul processus.
- En mode Sondage, la séance envoie encore la bonne réponse et un classement (RB-14).
