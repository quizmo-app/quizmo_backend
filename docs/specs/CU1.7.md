# CU1.7 — Modifier, déplacer ou supprimer un quiz

Résumé du cahier de recette de zeki (03/12/2026, qualité, sprint 2).

> En tant qu'enseignant propriétaire d'un quiz, je modifie, déplace ou supprime un quiz depuis
> l'éditeur de cours, afin de corriger ou réorganiser mes quiz sans les recréer.

## Endpoints

| Méthode | Chemin | Succès |
|---|---|---|
| PUT | `/api/quiz/{idQuiz}` | 200 : le quiz relu, même corps que `GET /api/quiz/{idQuiz}` |
| DELETE | `/api/quiz/{idQuiz}` | 204 ; questions et insertions supprimées en cascade |
| PUT | `/api/cours/{idCours}/structure` | déplacement : route de QM-17, rien de nouveau |

Corps de `PUT /api/quiz/{idQuiz}` : le quiz **complet** (sémantique PUT), mêmes champs et mêmes
règles que la création (QM-12), **sans `apresPage`** (le déplacement passe par `/structure`) :

```json
{ "titre": "…", "dureeDefaut": 20,
  "questions": [ { "idQuestion": 12, "type": "QCM", "enonce": "…", "duree": 20, "configuration": {…} },
                 { "type": "QCM", "enonce": "nouvelle question", … } ] }
```

- question **avec** `idQuestion` → mise à jour, elle garde son identifiant ;
- question **sans** `idQuestion` → ajoutée ;
- question existante **absente** de la liste → supprimée ;
- l'ordre de la liste devient l'ordre des questions (`ordre` = 1, 2, 3…).

Contrôles, dans l'ordre : 401 `NON_AUTHENTIFIE` → 404 `QUIZ_INTROUVABLE` → 403 `ACCES_REFUSE`
→ 409 `COURS_VERROUILLE` (présentation du cours non terminée) → 400 `VALIDATION` (corps). Les
quatre premiers passent avant la lecture du corps. Rien n'est écrit si un contrôle échoue ; l'écriture
est une seule transaction.

## Hypothèses (le cahier ne les précise pas)

1. **Contrat du corps** : le front n'appelle pas encore ces routes. Le format ci-dessus reprend
   celui de la création et l'`idQuestion` que le front lit déjà dans `GET /api/quiz/{id}`.
2. **Identité des questions conservée** : sur `feature/lancerQuiz` et `feature/qm-40-…`,
   `reponses.question_id` est en `ON DELETE CASCADE`. Remplacer toutes les questions effacerait
   les résultats des séances passées ; on met donc à jour sur place.
3. `idQuestion` inconnu, d'un autre quiz ou en double → 400 `VALIDATION`, détail
   `questions[i].idQuestion` (`CHAMP_INVALIDE`).
4. « Cours en séance » = présentation QM-14 non terminée (`EN_PRESENTATION`, `QUIZ_EN_COURS`,
   `INTERROMPUE`), comme le verrou de QM-17. Code et statut repris de QM-17 (409 `COURS_VERROUILLE`).
5. Durée invalide = hors de 5..300 s (bornes de QM-12), pour `dureeDefaut` comme pour `duree`.
6. Panne de base : comme les routes QM-12 (`DbDep`), 500 `ERREUR_INTERNE` après rollback.

## Points ouverts (ne pas trancher seul)

1. Supprimer un quiz (ou une question) **déjà joué** efface ses résultats par cascade, une fois
   les séances (QM-15/QM-40) fusionnées. Faut-il l'interdire, comme pour les cours (QM-17, point 1) ?
2. Une séance de quiz active (QM-15) doit-elle aussi verrouiller le quiz ? (pas encore sur `main`)

## Tests de recette → pytest (`tests/test_cu17_gestion_quiz.py`)

Jeu de données : A possède C1 (10 p), Q1 après p.3 (3 QCM, 20 s), Q2 après p.8. B : droits.

| Recette | Attendu |
|---|---|
| R17-01 Titre et durée | 200, relu par `GET /api/quiz` et dans `GET /api/cours/{id}` |
| R17-02 Ajouter / supprimer / réordonner | 200, ordre relu = ordre envoyé, ids conservés |
| R17-03 Règles non respectées | 400 `VALIDATION`, détails sur `titre`, `options`, `dureeDefaut` ; base inchangée |
| R17-04 Correction après erreur | 200, pas de doublon (quiz, questions) |
| R17-05 Autre enseignant | 403, Q1 inchangé |
| R17-06 Quiz 9999 | 404 |
| R17-07 Sans jeton | 401 `NON_AUTHENTIFIE` (PUT et DELETE) |
| R17-08 Modifier en séance | 409, Q1 inchangé |
| R17-09 Déplacer p.3 → p.5 | après p.5, plus après p.3 |
| R17-10 Page 0 / 11 | 422 `POSITION_INVALIDE`, toujours après p.3 |
| R17-11 Supprimer | 204, `GET` → 404, questions et insertions supprimées |
| R17-13 Supprimer en séance | 409, Q2 présent |
| R17-14 Supprimer le quiz d'un autre | 403, Q1 présent |

R17-12 (annuler la confirmation) est côté front : aucun appel n'est envoyé, rien à tester ici.
