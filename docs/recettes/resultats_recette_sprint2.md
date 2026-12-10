# Résultats de la recette fonctionnelle e2e — sprint 2

Méthode : chaque story est testée **sur sa propre branche front** (`origin/feature/...`, worktree isolé) contre le **back `develop`**, base et stockage neufs par branche, Playwright + Chromium (headed pour qm-15 à qm-30, headless pour qm-40 et les relectures). Les données d'autres stories sont préparées par l'API ou directement en base (il n'existe **aucune route « rejoindre »** côté back : les participants sont insérés en base).
Scénarios dans `e2e/tests/` ; relance : `e2e/run-branch.sh <branche> <spec> [--keep]` (`HEADLESS=1` pour sans fenêtre). Captures : `e2e/captures/<branche>/`.

Statuts : OK · KO · NT (non testé, raison donnée) · Manuel (à faire par Zeki). Convention : « NT – bloqué par KO RLxx » = l'écran est cassé, le comportement serveur a été vérifié par API.

## Synthèse

| Branche | Cahier | OK | KO | NT | Manuel | Auteur des commits |
|---|---|---|---|---|---|---|
| cu1-7-modifier-quiz | CU1.7 | 14 | 0 | 0 | 0 | Aleksa |
| qm-15-lancer-quiz | QM-15 | 8 | 2 | 3 | 1 | Anolty-R |
| qm-16-mettre-a-jour-version-cours | QM-16 | 6 | 2 | 1 | 1 | Anolty-R |
| qm-19-piloter-question | QM-7 | 12 | 0 | 0 | 2 | Aleksa |
| qm-21-resultats-question | QM-21 | 12 | 0 | 1 | 1 | Anolty-R |
| qm-24-bareme-type-quiz | QM-24 | 12 | 2 | 1 | 0 | Anolty-R (front) / mq2vin (back) |
| qm-26-image-question | QM-26 | 15 | 0 | 1 | 0 | Aleksa |
| qm-27-previsualiser-quiz | CU1.10 | 8 | 0 | 1 | 0 | Aleksa |
| qm-30-dupliquer-quiz | QM-30 | 10 | 2 | 1 | 0 | Aleksa (front) / CAI Luc (back) |
| qm-40-consulter-classement | QM-40 | 8 | 0 | 1 | 1 | Aleksa |

(QM-29 : pas de branche front, hors de cette passe.)

### KO bloquants / majeurs à traiter
| KO | Gravité | Cause | Personne concernée |
|---|---|---|---|
| RL-01 (+ écrans qui en dépendent) | **Bloquant** | Front attend `etat: 'EN_ATTENTE'`, le back renvoie `SALLE_ATTENTE` → après « Lancer le quiz » l'écran affiche le podium vide au lieu de la salle d'attente | Anolty-R (front qm-15) |
| RB-12, RB-14 | Majeur | Points live (`app/sessions/bareme.py`) ignorent le barème QM-24 : bonus rapidité non désactivable, Sondage note quand même et révèle la bonne réponse | mq2vin / auteur du code session (back) |
| RDUP-04, RDUP-07 | Majeur | La duplication ne copie pas l'image des questions | CAI Luc (back duplication) |
| RL-08 | Majeur | Annulation en salle d'attente : aucun évènement WebSocket, les étudiants ne sont pas prévenus | auteur du code session (back) |
| RV-01, RV-02 | Mineur | Contrat QM-16 différent du cahier (200 au lieu de 201, `alertes` au lieu de `quizARepositionner`) | CAI Luc / Anolty-R : à trancher |

---

## cu1-7-modifier-quiz — CU1.7 (R17-01..14) : 14 OK
Tous OK. Notes : R17-10 l'UI n'offre que les pages 1..N ; R17-07 la session expirée propose « Se reconnecter ».

## qm-15-lancer-quiz — QM-15 (RL-01..14)
| ID | Statut | Constat |
|---|---|---|
| RL-01 | **KO** | Voir détail |
| RL-02 | OK | Deux lancements : codes distincts de 6 caractères |
| RL-03 | NT | Bloqué par KO RL-01 ; API : démarrage OK, `question:debut` reçu par les 2 étudiants |
| RL-04 | NT | Bloqué par KO RL-01 ; API : démarrage sans participant → 409, session reste en salle d'attente |
| RL-05 | OK | Quiz vide : lancement refusé, aucune séance créée. Message générique « Impossible d'ouvrir la séance du quiz. » (observation) |
| RL-06 | OK | Pas de bouton sur une page de cours ; API 409 |
| RL-07 | OK | B : pas de bouton ; sans jeton → /connexion ; session inconnue 404 |
| RL-08 | **KO** | Voir détail |
| RL-09 | OK (API) | Relance : même code, une seule session en base. (Écran de reprise non vérifiable, RL-01) |
| RL-10 | OK | Nouvelle session, nouveau code, réponses précédentes conservées (via API) |
| RL-11 | NT | Aucune route/écran pour rejoindre : règle « joue à partir de la question suivante » non testable. Observation : un participant ajouté pendant la Q2 peut répondre à la Q2 |
| RL-12 | Manuel | Coupure réseau / scan QR sur téléphone réel – à faire par Zeki |
| RL-13 | OK | Points entre 500 et 1000, plus rapide > plus lent, faux = 0, multiple partiel = 0 |
| RL-14 | OK (API) | Classement final 1, 1, 3 (égalité = même rang) |

**KO RL-01 — Bloquant — front (Anolty-R).** Étapes : présenter C1, se placer sur le quiz, cliquer « Lancer le quiz ». Attendu : salle d'attente avec code, QR, lien. Obtenu : écran « 3. PODIUM — Aucun score enregistré pour cette séance ». Le back a bien créé la séance (`etat: "SALLE_ATTENTE"`) mais `QuizSession.ts` / `QuizSessionView.tsx` / `useQuizSession.ts` testent `'EN_ATTENTE'` (valeur du mock). Un `PUT /presentation/position` part aussi après le clic (409). La route front `/rejoindre/:code` n'existe pas non plus. Capture : `captures/qm-15-lancer-quiz/KO_RL-01.png`.

**KO RL-08 — Majeur — back.** Étapes : séance en salle d'attente avec un étudiant connecté en WebSocket, `POST /sessions/{id}/annuler`. Attendu : « étudiants prévenus ». Obtenu : état ANNULEE en base, mais aucun message reçu par l'étudiant (`SessionService.cancel` ne diffuse rien). Capture : `captures/qm-15-lancer-quiz/KO_RL-08.png`. « Code plus utilisable » non testable (pas de route rejoindre).

## qm-16-mettre-a-jour-version-cours — QM-16 (RV-01..10)
| ID | Statut | Constat |
|---|---|---|
| RV-01 | **KO** | Voir détail (contrat) ; fonctionnellement v2 créée, Q1/Q2 aux pages 3 et 8 |
| RV-02 | **KO** | Voir détail ; Q2 est replacé page 6 et le récapitulatif l'affiche |
| RV-03 | OK | Quiz page 6 reste en place avec un PDF de 6 p |
| RV-04 | OK | PDF de 15 p : quiz inchangés, aucune alerte |
| RV-05 | NT | Limite de versions « à clarifier ». Observation : v1 conservée (inactive) après un import |
| RV-06 | OK | Présentation en version 2, 6 pages |
| RV-07 | OK | Q2 repositionné page 5 et enregistré |
| RV-08 | OK | Absent / vide / .docx : erreur affichée, aucune version créée |
| RV-09 | OK | Cours 9999, cours de B : pas de bouton ; sans jeton : refus |
| RV-10 | Manuel | Panne base non simulable depuis le navigateur (couvert par pytest) |

**KO RV-01 / RV-02 — Mineur — contrat.** Étapes : importer un PDF de 10 p (RV-01) / 6 p (RV-02) sur C1. Attendu (cahier) : `201`, `numeroVersion`, `nbQuizReappliques = 2` ; en RV-02 `quizARepositionner` contenant Q2 (statut A_REPOSITIONNER). Obtenu : `200`, champs `version`, `nbPages`, `insertions`, `alertes:[{titre, apresPageAvant, apresPage}]` ; pas de statut A_REPOSITIONNER (Q2 est replacé après la dernière page). Comportement utilisateur correct, écart avec le cahier : à trancher (aligner le cahier ou le back). Captures : `captures/qm-16-mettre-a-jour-version-cours/KO_RV-01.png`, `KO_RV-02.png`.

## qm-19-piloter-question — QM-7 (RP-01..14)
| ID | Statut | Constat |
|---|---|---|
| RP-01 | OK | Question + image + choix sur l'écran enseignant et 2 écrans étudiants |
| RP-02..RP-05 | OK | Réponse enregistrée, compteur 1/2, doublon ignoré (1 ligne), réponse tardive refusée, horloge du téléphone décalée de +10 min sans effet |
| RP-06 | OK | Fin réelle du chrono (20 s) : correction, bonne/mauvaise réponse affichées |
| RP-07..RP-11 | OK | Clôture anticipée, points dégressifs (999 / 898 / 0), classement mis à jour, transitions invalides 409, droits 403/401/404/404 |
| RP-12 | Manuel | Reconnexion (coupure réseau réelle) – à faire par Zeki |
| RP-13 | Manuel | Latence < 1 s sur 2 smartphones – à faire par Zeki |
| RP-14 | OK | Podium enseignant et étudiant, séance TERMINEE |

Note : seul le QCM est jouable en direct (le back n'accepte que des identifiants de choix ; l'écran étudiant affiche « ne se répond pas encore depuis le téléphone » pour les autres types).

## qm-21-resultats-question — QM-21 (RR-01..14)
| ID | Statut | Constat |
|---|---|---|
| RR-01..RR-04 | OK | Répartition, 68 / 24 / 8 %, taux de réussite 61 %, temps moyen « 4,9 s », cas sans réponse |
| RR-05 | OK | Avant clôture : 409 `QUESTION_NON_CLOSE`, écran « Résultats indisponibles » |
| RR-06, RR-07 | OK | Rechargement et après la séance |
| RR-08, RR-09 | OK | Paires à relier 100/50/100 %, libre regroupé O(n)/o(n), 10 lignes + « Autres » |
| RR-10, RR-11 | OK | Sondage sans taux ni bonne réponse ; aucun pseudo exposé |
| RR-12 | NT | Écran étudiant absent de cette branche ; `question:fin` vérifié : pas de répartition (mais contient `bonneReponse`) |
| RR-13 | OK | 403 / 401 / 404 / 404 ; sans jeton : « Votre session a expiré » |
| RR-14 | Manuel | Panne base non simulable (couvert par pytest) |

Les réponses sont insérées en base (pas de saisie étudiante dans cette branche).

## qm-24-bareme-type-quiz — QM-24 (RB-01..15)
12 OK, 1 NT (RB-05 : non atteignable depuis l'UI), 2 KO. RB-13 OK pour le QCM seulement. RB-11 : 994 / 749 / 504 points.

**KO RB-12 — Majeur — back.** Étapes : quiz avec bonus rapidité désactivé, répondre à 15 s en direct. Attendu : 1000 points (pas de bonus). Obtenu : 624. Capture : `captures/qm-24-bareme-type-quiz/KO_RB-12.png`.
**KO RB-14 — Majeur — back.** Étapes : quiz en mode Sondage, répondre en direct. Attendu : pas de points, pas de bonne réponse. Obtenu : 1000 points et `question:fin` expose `bonneReponse`, `estCorrecte`, `pointsGagnes`. Capture : `KO_RB-14.png`.
Cause commune : `app/sessions/bareme.py` utilise des constantes 500..1000 et ignore le barème QM-24.

## qm-26-image-question — QM-26 (RIMG-01..16)
15 OK, 1 NT (RIMG-15, panne disque/base non simulable). Messages d'erreur conformes (format, taille, image illisible, session expirée) ; SVG servi avec CSP sandbox. RIMG-10 préparé en base car la duplication ne copie pas les images (voir QM-30).

## qm-27-previsualiser-quiz — CU1.10 (R110-01..09)
8 OK, 1 NT (R110-06, à clarifier).

## qm-30-dupliquer-quiz — QM-30 (RDUP-01..13)
10 OK, 1 NT (RDUP-13, à clarifier ; le dialogue ne propose que des pages existantes), 2 KO.
**KO RDUP-04 / RDUP-07 — Majeur — back (CAI Luc).** Étapes : dupliquer un quiz dont une question a une image ; ouvrir la copie. Attendu : contenu identique, image comprise ; RDUP-07 : la copie garde son image si la source est supprimée. Obtenu : `GET /api/quiz/{copie}` → `questions[0].image: null`. Le helper `contenu()` du test pytest exclut apparemment les images. Captures : `captures/qm-30-dupliquer-quiz/KO_RDUP-04.png`, `KO_RDUP-07.png`.

## qm-40-consulter-classement — QM-40 (RC-01..10)
| ID | Statut | Constat |
|---|---|---|
| RC-01..RC-07 | OK | Top 10 + ma ligne, message d'attente, 12e sous le top 10, égalité rang 3/3 « ex aequo », mise à jour sans recharger (sondage 3 s), podium « Classement final », réouverture après la séance |
| RC-08 | NT | Classement cumulé « à valider avec le client ». Aucun onglet « Cumulé » affiché |
| RC-09 | Manuel | Coupure réseau – à faire par Zeki |
| RC-10 | OK | 403 / 401 / 404 ; écran « Ce navigateur n'a pas rejoint la séance » |

---

## Observations hors cahier
- Formulaire de création de quiz : « Après la page » = 0 par défaut → « La position choisie est hors du cours. » (Mineur).
- Suppression de cours : message « avec ses PDF et les résultats associés » (formulation).
- Pas de route « rejoindre » côté back ni d'écran côté front (`/rejoindre/:code` redirige vers le tableau de bord) : empêche RL-11, la saisie étudiante et tout parcours bout en bout.
- Seul le QCM est jouable en direct (RELIER et LIBRE non).
- Points live calculés sans tenir compte du barème (voir RB-12/RB-14).

## Reste à faire
- Relancer toutes les specs sur `develop` après fusion (`e2e/run-branch.sh`).
- Manuel (Zeki) : RL-12 (QR / réseau), RP-12, RP-13, RV-10 (panne), RC-09, RR-14.
- La couverture pytest est dans `docs/recettes/couverture_sprint2.md`.
