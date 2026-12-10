# CU1.10 — Prévisualiser un quiz

Résumé du cahier de recette de zeki (03/12/2026, qualité, sprint 2).

> En tant qu'enseignant propriétaire d'un quiz, je le prévisualise comme le verra l'étudiant,
> avec son minuteur, afin de vérifier énoncés, images et bonnes réponses avant la séance,
> sans créer de participant ni de résultat.

## Endpoint

Aucune nouvelle route : le cahier désigne `GET /api/quiz/{idQuiz}` (QM-12, image ajoutée par QM-26).

| Méthode | Chemin | Succès |
|---|---|---|
| GET | `/api/quiz/{idQuiz}` | 200 : questions dans l'ordre (`ordre`), `enonce`, `duree` (minuteur), `configuration` avec les bonnes réponses (`correcte`), `image: { idMedia, urlRelative } \| null` |
| GET | `/api/medias/{uuid}` | 200, sans jeton (QM-26), pour afficher l'image dans l'aperçu |

Contrôles : 401 `NON_AUTHENTIFIE` → 404 `QUIZ_INTROUVABLE` → 403 `ACCES_REFUSE`. Lecture seule :
aucune écriture en base, quel que soit le résultat.

## Hypothèses (le cahier ne les précise pas)

1. **Correction côté front** : « correcte / incorrecte » et l'affichage de la bonne réponse
   (R110-03/04) sont calculés par l'aperçu à partir de `configuration.options[].correcte`, déjà
   renvoyé à l'enseignant propriétaire. Pas de route de correction : elle n'est pas dans le cahier
   et ne pourrait rien écrire.
2. **Minuteur côté front** : sa durée est `duree` de chaque question ; le back n'en garde aucun état.
3. **Redirection R110-09** : faite par le front sur le 401.

## Point ouvert (cahier, section 3)

Comportement du minuteur arrivé à 0 (passage automatique ou « temps écoulé ») : R110-06 en attente.
Entièrement côté front, il ne bloque pas le back.

## Tests de recette → pytest (`tests/test_cu110_previsualiser_quiz.py`)

Jeu de données : A possède Q1 (3 QCM de 20 s, la 2e avec une image PNG) dans un cours qui a aussi
un classement ; B pour les droits.

| Recette | Attendu | Test |
|---|---|---|
| R110-01 Ouvrir l'aperçu | 1re question : énoncé, choix, durée 20 s ; image servie sans jeton | `test_r110_01_ouvrir_l_apercu` |
| R110-02 Naviguer | 3 questions, `ordre` 1, 2, 3, dans l'ordre du quiz | `test_r110_02_naviguer` |
| R110-03 Bonne réponse | l'option choisie est marquée `correcte` | `test_r110_03_bonne_reponse` |
| R110-04 Mauvaise réponse | non `correcte`, la bonne option est identifiable | `test_r110_04_mauvaise_reponse` |
| R110-05 Aucune trace | base identique ; aucune séance, participant ni réponse ; classement inchangé | `test_r110_05_aucune_trace` |
| R110-06 Fin du minuteur | à clarifier, côté front | — |
| R110-07 Autre enseignant | 403 `ACCES_REFUSE`, rien n'est écrit | `test_r110_07_quiz_d_un_autre_enseignant` |
| R110-08 Quiz 9999 | 404 `QUIZ_INTROUVABLE` | `test_r110_08_quiz_inexistant` |
| R110-09 Sans jeton | 401 `NON_AUTHENTIFIE` | `test_r110_09_sans_session` |
