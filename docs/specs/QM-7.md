# QM-7 — Piloter une question

Résumé du cahier de recette de Zeki (03/12/2026, sprint 2) :
`Cahier de recette - QM-7 Piloter une question.pdf`.

> En tant qu'enseignant animant une séance, je lance une question, suis les réponses en temps
> réel et clôture la question à la fin du chrono, afin d'afficher tout de suite la correction et
> les résultats.

Règles : le chrono fait foi côté serveur ; une réponse par participant et par question ; réponse
tardive rejetée ; latence inférieure à 1 seconde.

## Décisions prises avec l'utilisateur

1. **Temps réel par WebSocket** (comme le cahier), et non par polling comme QM-15. Connexions et
   chronos en mémoire (`app/sessions/direct.py`, `Diffuseur` sur `app.state`) : **un seul worker
   uvicorn**.
2. **Réponses des étudiants incluses, au minimum** : par le WebSocket, identifiées par le jeton
   participant existant ; seuls les QCM sont notés (`bareme.py`). Rejoindre (CU2.3) n'a toujours
   pas de route : les tests passent par `SessionRepository.add_participant`.
3. **URL par `idSession`** (cohérent avec QM-15) et non `{code}` comme dans le cahier.
4. **QM-7 pilote les questions** : `POST /api/sessions/{id}/demarrer` (QM-15) passe la session en
   `EN_COURS` **sans ouvrir de question** ; l'enseignant démarre puis clôt chaque question.
   `question-suivante` reste un raccourci (clore la question en cours puis ouvrir la suivante, ou
   terminer après la dernière). `test_rl03` et `test_rl14` (QM-15) ont été adaptés.
5. **Répartition des réponses** : les options choisies (liste JSON) sont écrites dans
   `reponses.contenu`, la colonne de QM-21, avec le temps de réponse serveur dans
   `reponses.secondes_ecoulees` ; `ReponseRecord.choix` les relit pour un QCM. La colonne
   `reponses.choix` prévue au départ a été fusionnée dans `contenu` lors de l'intégration du
   sprint 2 (une seule source pour QM-7 et QM-21). **Changement de schéma à signaler à
   l'équipe** ; une base locale
   existante doit être supprimée (`data/quizmo.db`), `CREATE TABLE IF NOT EXISTS` n'ajoutant pas
   la colonne.

## Endpoints

| Méthode | Chemin | Effet |
|---|---|---|
| POST | `/api/sessions/{id}/questions/{idQuestion}/demarrer` | 200 : question `EN_COURS`, chrono serveur lancé, `question:debut` diffusé |
| POST | `/api/sessions/{id}/questions/{idQuestion}/clore` | 200 : « Clore maintenant », question `CLOSE`, `question:fin` + `classement:maj` |
| WS | `/api/sessions/{id}/ws` | enseignant (JWT : en-tête, cookie, ou `QUIZMO_UTILISATEUR_DEV`) |
| WS | `/api/sessions/{id}/ws?jeton={jetonParticipant}` | étudiant |

Le corps renvoyé est celui de QM-15 ; `questionCourante` gagne `etat` (`EN_COURS` / `CLOSE`).
L'état d'une question se déduit des colonnes existantes : `EN_COURS` si
`question_courante > derniere_question_fermee`, `CLOSE` si égales.

Erreurs HTTP : 401 `NON_AUTHENTIFIE` ; 403 `ACCES_REFUSE` ; 404 `SESSION_INTROUVABLE` /
`QUESTION_INTROUVABLE` ; 409 `SESSION_ETAT_INVALIDE` (question déjà en cours ou close, autre
question en cours, hors ordre, session pas encore démarrée). Refus à l'ouverture du WebSocket :
code de fermeture `4000 + statut` (4401, 4403, 4404).

## Évènements WebSocket `{"type": ..., "donnees": {...}}`

| Type | Sens | Destinataires | `donnees` |
|---|---|---|---|
| `question:debut` | serveur → | tous (et à la reconnexion) | `idQuestion, ordre, type, enonce, choix[{id, libelle}], choixMultiple, image{idMedia, urlRelative}\|null, duree, ouverteLe, tempsRestant` |
| `reponse:envoyer` | → serveur | étudiant | `idQuestion, choix[]` (tout horodatage client est ignoré) |
| `reponse:accuseReception` | serveur → | l'étudiant | `idQuestion` |
| `reponse:refusee` | serveur → | l'étudiant | `idQuestion, erreur, message` |
| `compteur:maj` | serveur → | enseignant | `idQuestion, nbReponses, nbParticipants` |
| `question:fin` | serveur → | enseignant | `idQuestion, bonneReponse[], repartition[{id, libelle, correcte, nbReponses}], nbReponses, nbParticipants` |
| `question:fin` | serveur → | chaque étudiant | `idQuestion, bonneReponse[], aRepondu, estCorrecte, pointsGagnes, scoreTotal` |
| `classement:maj` | serveur → | tous | `classement[{rang, pseudo, score}]` |
| `session:fin` | serveur → | tous | `classement[{rang, pseudo, score}]` (podium final) |

Codes de `reponse:refusee` : `REPONSE_DEJA_ENVOYEE`, `REPONSE_HORS_DELAI`,
`QUESTION_NON_OUVERTE`, `CHOIX_INVALIDE`, `VALIDATION` (message mal formé).

## Hypothèses (non tranchées par le cahier)

- **Points** : barème de QM-15 conservé, 500 à 1000 selon le temps restant, 0 si faux ou hors
  temps (« jusqu'à 1000 » du cahier QM-7 est compatible ; point « à clarifier » du cahier).
- Questions jouées **dans l'ordre**, sans saut ; une question close ne se rejoue pas.
- Pas de délai de grâce : une réponse est acceptée tant que `écoulé ≤ durée` (horloge serveur,
  à la microseconde).
- Une réponse refusée (doublon, tardive, choix invalide) n'est pas enregistrée.
- `question:debut` n'envoie jamais `correcte` ; `bonneReponse` n'est envoyé qu'à la clôture.
- Seuls les QCM se jouent en direct ; une réponse à une question `LIBRE` / `RELIER` est refusée
  (`CHOIX_INVALIDE`) en attendant CU2.4.
- Reconnexion (RP12) : seul `question:debut` est renvoyé, avec le temps restant ; les résultats
  d'une question déjà close ne sont pas renvoyés.
- `session:fin` est émis quand `question-suivante` termine la session. **Non émis** quand la
  présentation (QM-14 `quiz/cloturer`, `terminer`) ferme une session en cours.
- Si le serveur redémarre pendant une question, son chrono est perdu : l'enseignant la clôt avec
  `clore` (les réponses tardives restent refusées par l'horloge).

## Tests de recette → pytest (`tests/test_qm7_piloter_question.py`)

| Recette | Test |
|---|---|
| RP01 Démarrer une question | `test_rp01_demarrer_une_question` |
| RP02 Répondre dans le temps | `test_rp02_repondre_dans_le_temps` |
| RP03 Doublon | `test_rp03_doublon` |
| RP04 Réponse tardive | `test_rp04_reponse_tardive_apres_le_chrono`, `test_rp04_reponse_tardive_apres_la_cloture` |
| RP05 Horloge serveur | `test_rp05_horloge_serveur` |
| RP06 Fin du chrono | `test_rp06_fin_du_chrono` (durée ramenée à 1 s en base) |
| RP07 Clôture anticipée | `test_rp07_cloture_anticipee` |
| RP08 Points dégressifs | `test_rp08_points_degressifs` |
| RP09 Classement mis à jour | `test_rp09_classement_mis_a_jour` |
| RP10 Transition invalide | `test_rp10_transition_invalide`, `test_rp10_question_avant_le_demarrage_de_la_session` |
| RP11 Droits | `test_rp11_droits` (demarrer, clore), `test_rp11_droits_websocket` |
| RP12 Reconnexion | `test_rp12_reconnexion` |
| RP13 Latence | `test_rp13_latence_accuse_reception` (en local ; la mesure sur smartphones reste manuelle) |
| RP14 Fin de session | `test_rp14_fin_de_session` |

Hors cahier : `test_question_suivante_pilote_aussi_les_questions`,
`test_choix_invalide_refuse_sans_compter`, `test_reponse_mal_formee`,
`test_choix_valides_qcm_simple_et_multiple`.
