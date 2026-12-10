# Couverture pytest des cahiers de recette — Sprint 2

Base : `develop`, `uv run pytest` = **456 tests verts** au moment de l'analyse.
Légende : **Couvert** = un test pytest vérifie le résultat attendu côté back ; **Partiel** = seule une partie (API sans UI, ou cas voisin) est testée ; **Non couvert** = aucun test pytest.
Les parties purement affichage (React) ne sont jamais couvertes par pytest : un test marqué « Couvert (API) » vérifie le contrat JSON, pas l'écran.
Aucun test pytest n'a été ajouté pour ce document.

## CU1.10 — Prévisualiser un quiz (`tests/test_cu110_previsualiser_quiz.py`)
| ID | Scénario | Test(s) pytest | Statut |
|---|---|---|---|
| R110-01 | Ouvrir l'aperçu | `test_r110_01_ouvrir_l_apercu` (payload GET quiz ; affichage non testé) | Partiel |
| R110-02 | Naviguer | `test_r110_02_naviguer` (ordre des questions dans le JSON) | Partiel |
| R110-03 | Bonne réponse | `test_r110_03_bonne_reponse` (bonnes réponses exposées ; verdict = front) | Partiel |
| R110-04 | Mauvaise réponse | `test_r110_04_mauvaise_reponse` (idem) | Partiel |
| R110-05 | Aucune trace | `test_r110_05_aucune_trace` | Couvert |
| R110-06 | Fin du minuteur | — (à clarifier dans le cahier) | Non couvert |
| R110-07 | Quiz d'un autre | `test_r110_07_quiz_d_un_autre_enseignant` | Couvert |
| R110-08 | Quiz inexistant | `test_r110_08_quiz_inexistant` | Couvert |
| R110-09 | Sans session | `test_r110_09_sans_session` | Couvert (API ; redirection = front) |

## CU1.7 — Modifier / déplacer / supprimer un quiz (`tests/test_cu17_gestion_quiz.py`)
| ID | Scénario | Test(s) pytest | Statut |
|---|---|---|---|
| R17-01 | Modifier titre et durée | `test_r17_01_modifier_le_titre_et_la_duree` | Couvert |
| R17-02 | Ajouter/supprimer/réordonner | `test_r17_02_ajouter_supprimer_reordonner_des_questions` | Couvert |
| R17-03 | Règles de gestion | `test_r17_03_regles_de_gestion_non_respectees`, `test_id_question_qui_n_est_pas_dans_ce_quiz` | Couvert |
| R17-04 | Correction après erreur | `test_r17_04_correction_apres_erreur` | Couvert |
| R17-05 | Quiz d'un autre | `test_r17_05_quiz_d_un_autre_enseignant` | Couvert |
| R17-06 | Quiz inexistant | `test_r17_06_quiz_inexistant` | Couvert |
| R17-07 | Sans session | `test_r17_07_sans_session` | Couvert (API) |
| R17-08 | Cours en séance | `test_r17_08_cours_en_seance` | Couvert |
| R17-09 | Déplacer | `test_r17_09_deplacer_un_quiz` | Couvert |
| R17-10 | Position invalide | `test_r17_10_position_invalide` | Couvert |
| R17-11 | Supprimer + confirmer | `test_r17_11_supprimer_avec_confirmation`, `test_supprimer_retire_le_quiz_de_toutes_les_versions` | Couvert |
| R17-12 | Supprimer puis annuler | — (comportement 100 % front) | Non couvert |
| R17-13 | Supprimer en séance | `test_r17_13_supprimer_en_seance` | Couvert |
| R17-14 | Supprimer le quiz d'un autre | `test_r17_14_supprimer_le_quiz_d_un_autre` | Couvert |

## QM-15 — Lancer un quiz (`tests/test_qm15_lancer_quiz.py`)
| ID | Scénario | Test(s) pytest | Statut |
|---|---|---|---|
| RL-01 | Lancer | `test_rl01_lancer` (code + lien ; QR = front) | Partiel |
| RL-02 | Codes uniques | `test_rl02_codes_uniques`, `test_rl02_code_deja_actif_est_regenere` | Couvert |
| RL-03 | Démarrer | `test_rl03_demarrer` | Couvert |
| RL-04 | Aucun participant | `test_rl04_aucun_participant` | Couvert |
| RL-05 | Quiz vide | `test_rl05_quiz_vide` | Couvert |
| RL-06 | Pas un quiz | `test_rl06_page_qui_n_est_pas_un_quiz` | Couvert |
| RL-07 | Droits | `test_rl07_droits_lancement`, `test_rl07_droits_session` | Couvert |
| RL-08 | Annuler en salle d'attente | `test_rl08_annuler_en_salle_d_attente`, `test_rl08_annuler_impossible_apres_le_demarrage` | Couvert (API ; « étudiants prévenus » côté WS non vérifié) |
| RL-09 | Quiz déjà lancé | `test_rl09_quiz_deja_lance` | Couvert |
| RL-10 | Quiz déjà joué | `test_rl10_quiz_deja_joue` | Couvert |
| RL-11 | Arrivée en retard | — | Non couvert |
| RL-12 | Coupure réseau | `tests/test_qm7_piloter_question.py::test_rp12_reconnexion` (cas voisin, pendant le chrono) | Partiel |
| RL-13 | Calcul des points | `test_rl13_*` (5 tests) | Couvert |
| RL-14 | Fin du quiz | `test_rl14_fin_du_quiz_classement_final_avec_egalite` | Couvert |

## QM-16 — Mettre à jour la version (`tests/test_qm16_mettre_a_jour_version.py`, `tests/test_qm17_gestion_cours.py`)
| ID | Scénario | Test(s) pytest | Statut |
|---|---|---|---|
| RV-01 | PDF de même longueur | `test_qm17::test_t06_version_de_12_pages` (cas voisin : 12 p ; pas de test à 10 p avec `nbQuizReappliques = 2`) | Partiel |
| RV-02 | PDF plus court | `test_rv02_pdf_plus_court`, `test_qm17::test_t08_version_de_6_pages` | Couvert |
| RV-03 | Page limite | `test_rv03_page_limite` | Couvert |
| RV-04 | PDF plus long | `test_qm17::test_t06_version_de_12_pages` | Couvert |
| RV-05 | Ancienne version conservée | `test_rv05_anciennes_versions_jamais_purgees`, `test_qm17::test_t07_ancienne_version_archivee` | Couvert (purge > 3 : à clarifier) |
| RV-06 | Version courante présentée | `test_rv06_presentation_utilise_le_nouveau_pdf` | Couvert |
| RV-07 | Repositionner | `test_rv07_repositionner_apres_pdf_plus_court` | Couvert |
| RV-08 | Fichier invalide | `test_rv08_fichier_absent`, `test_rv08_fichier_vide_ou_docx`, `test_rv08_rien_n_est_cree` | Couvert |
| RV-09 | Droits | `test_rv09_cours_introuvable`, `test_rv09_sans_jeton`, `test_rv09_cours_d_un_autre_enseignant` | Couvert |
| RV-10 | Erreur serveur | `test_qm17::test_version_bdd_en_panne_apres_ecriture_du_fichier` | Couvert |

## QM-21 — Résultats d'une question (`tests/test_qm21_resultats_question.py`)
| ID | Scénario | Test(s) pytest | Statut |
|---|---|---|---|
| RR-01 | Résultats en direct (QCM) | `test_rr01_resultats_en_direct_qcm`, `test_reponse_envoyee_en_direct_visible_dans_les_resultats` | Couvert (GET ; `question:fin` côté WS vu dans QM-7) |
| RR-02 | Pourcentages | `test_rr02_pourcentages_calcules_sur_les_reponses_recues` | Couvert |
| RR-03 | Taux de réussite et temps moyen | `test_rr03_taux_de_reussite_et_temps_moyen` | Couvert |
| RR-04 | Aucune réponse | `test_rr04_aucune_reponse` | Couvert |
| RR-05 | Avant la clôture | `test_rr05_avant_la_cloture` | Couvert |
| RR-06 | Rechargement | `test_rr06_et_rr07_meme_resultat_apres_rechargement_et_apres_la_seance` | Couvert |
| RR-07 | Après la séance | idem | Couvert |
| RR-08 | Points à relier | `test_rr08_points_a_relier` | Couvert |
| RR-09 | Réponse libre | `test_rr09_reponse_libre_regroupe_sans_tenir_compte_de_la_casse` (casse ; troncature 10 lignes / « Autres » non vérifiée) | Partiel |
| RR-10 | Quiz Sondage | `test_rr10_quiz_sondage_pas_de_taux_ni_de_bonne_reponse` | Couvert |
| RR-11 | Anonymat | `test_rr11_aucun_pseudo_dans_la_reponse` (JSON ; écran non testé) | Partiel |
| RR-12 | Côté étudiant | — (affichage front / WS) | Non couvert |
| RR-13 | Droits | `test_rr13_autre_enseignant`, `_sans_jeton`, `_session_inconnue`, `_question_inconnue` | Couvert |
| RR-14 | Base indisponible | `test_rr14_base_indisponible` | Couvert |

## QM-24 — Barème et type (`tests/test_qm24_bareme_quiz.py`)
| ID | Scénario | Test(s) pytest | Statut |
|---|---|---|---|
| RB-01 | Barème par défaut | `test_rb01_bareme_par_defaut` | Couvert |
| RB-02 | Modifier les points | `test_rb02_modifier_les_points` | Couvert |
| RB-03 | Bornes acceptées | `test_rb03_bornes_acceptees` | Couvert |
| RB-04 | Valeurs refusées | `test_rb04_points_refuses`, `test_rb04_type_refuse` | Couvert |
| RB-05 | Question d'un autre quiz | `test_rb05_question_d_un_autre_quiz`, `test_rb05_bareme_incomplet` | Couvert |
| RB-06 | Passer en Sondage | `test_rb06_passer_en_sondage_masque_points_et_bonus`, `test_rb06_bonnes_reponses_conservees_en_base` | Couvert |
| RB-07 | Sondage → Noté sans bonne réponse | `test_rb07_sondage_vers_note_sans_bonne_reponse` | Couvert |
| RB-08 | Correction après 422 | `test_rb08_correction_apres_422` | Couvert |
| RB-09 | Séance en cours | `test_rb09_seance_en_cours` | Couvert |
| RB-10 | Barème figé | — | Non couvert |
| RB-11 | Calcul avec bonus | `test_rb11_calcul_avec_bonus` | Couvert |
| RB-12 | Calcul sans bonus | `test_rb12_calcul_sans_bonus` | Couvert |
| RB-13 | Exactitude | `test_rb13_qcm_multiple_partiellement_juste_vaut_zero`, `_relier_avec_une_paire_fausse_vaut_zero`, `_libre_o_n_accepte_sans_tenir_compte_de_la_casse` | Couvert (crédit partiel « à confirmer » dans le cahier) |
| RB-14 | Sondage en séance | `tests/test_qm21…::test_rr10…` (résultats seulement ; pas de test de score 0 ni d'absence de classement) | Partiel |
| RB-15 | Droits | `test_rb15_autre_enseignant`, `_sans_jeton`, `_quiz_introuvable`, `_lecture_quiz_introuvable` | Couvert |

## QM-26 — Image d'une question (`tests/test_qm26_image_question.py`)
| ID | Scénario | Test(s) pytest | Statut |
|---|---|---|---|
| RIMG-01 | Ajouter un PNG | `test_rimg01_ajouter_un_png` | Couvert (API) |
| RIMG-02 | Autres formats | `test_rimg02_autres_formats_autorises` | Couvert |
| RIMG-03 | 5 Mo pile | `test_rimg03_taille_limite` | Couvert |
| RIMG-04 | 5 Mo + 1 | `test_rimg04_trop_lourd` | Couvert |
| RIMG-05 | Format refusé | `test_rimg05_format_refuse` | Couvert |
| RIMG-06 | Fausse extension | `test_rimg06_fausse_extension` | Couvert |
| RIMG-07 | Fichier corrompu | `test_rimg07_fichier_corrompu` | Couvert |
| RIMG-08 | Stockage | `test_rimg08_stockage` | Couvert |
| RIMG-09 | Remplacer | `test_rimg09_remplacer_une_image` | Couvert |
| RIMG-10 | Remplacer une image partagée | `test_rimg10_remplacer_une_image_partagee` | Couvert |
| RIMG-11 | Retirer | `test_rimg11_retirer_l_image` | Couvert |
| RIMG-12 | Quiz d'un autre | `test_rimg12_quiz_d_un_autre_enseignant` | Couvert |
| RIMG-13 | Question inexistante | `test_rimg13_question_inexistante` | Couvert |
| RIMG-14 | Sans session | `test_rimg14_sans_session` | Couvert |
| RIMG-15 | Erreur d'écriture | `test_rimg15_*` (4 tests) | Couvert |
| RIMG-16 | SVG avec script | `test_rimg16_svg_avec_script`, `test_svg_avec_entites_refuse` | Couvert |

## QM-29 — Restaurer une version (`tests/test_restaurer_version_cours.py`)
| ID | Scénario | Test(s) pytest | Statut |
|---|---|---|---|
| RR-01 | Restaurer avec 2 versions | `test_rr01_restaurer_avec_deux_versions` | Couvert |
| RR-02 | Restaurer avec 3 versions | `test_rr02_restaurer_avec_trois_versions_purge_la_plus_ancienne` (avertissement de la confirmation = front) | Partiel |
| RR-03 | Annuler une restauration | `test_rr03_annuler_une_restauration` | Couvert |
| RR-04 | La purge épargne les quiz | `test_rr04_la_purge_epargne_les_quiz`, `test_restauration_reutilise_le_meme_quiz` | Couvert |
| RR-05 | PDF partagé | `test_rr05_fichier_pdf_partage_non_efface` | Couvert |
| RR-06 | Numérotation | `test_rr06_numerotation_jamais_reutilisee` | Couvert |
| RR-07 | Version courante | `test_rr07_restaurer_la_version_courante` | Couvert |
| RR-08 | Annuler la confirmation | — (front) | Non couvert |
| RR-09 | Une seule version | `test_rr09_une_seule_version_restaure_quand_meme_refuse` (API ; bouton masqué = front) | Partiel |
| RR-10 | Droits et données | `test_rr10_identifiant_mal_forme`, `_version_d_un_autre_cours`, `_cours_d_un_autre_enseignant`, `_sans_jeton`, `_cours_introuvable` | Couvert |
| RR-11 | Erreur base | `test_rr11_panne_base_pendant_la_transaction` | Couvert |

## QM-30 — Dupliquer un quiz (`tests/test_qm30_dupliquer_quiz.py`)
| ID | Scénario | Test(s) pytest | Statut |
|---|---|---|---|
| RDUP-01 | Même cours | `test_rdup_01_dupliquer_dans_le_meme_cours`, `…_juste_apres_q1_avant_les_elements_qui_le_suivaient` | Couvert (API ; ouverture éditeur = front) |
| RDUP-02 | Autre cours | `test_rdup_02_dupliquer_vers_un_autre_cours` | Couvert |
| RDUP-03 | Autre cours sans page | `test_rdup_03_autre_cours_sans_page` | Couvert |
| RDUP-04 | Contenu copié | `test_rdup_04_contenu_copie` | Couvert |
| RDUP-05 | Indépendance (copie) | `test_rdup_05_independance_de_la_copie` | Couvert |
| RDUP-06 | Indépendance (source) | `test_rdup_06_independance_de_la_source` | Couvert |
| RDUP-07 | Image supprimée sur la source | `tests/test_qm26…::test_rimg10_remplacer_une_image_partagee` (remplacement, pas retrait) | Partiel |
| RDUP-08 | Pas d'historique | `test_rdup_08_pas_d_historique_copie` | Couvert |
| RDUP-09 | Source d'un autre | `test_rdup_09_quiz_source_d_un_autre` | Couvert |
| RDUP-10 | Cible d'un autre | `test_rdup_10_cours_cible_d_un_autre` | Couvert |
| RDUP-11 | Inexistant | `test_rdup_11_source_ou_cible_inexistant` | Couvert |
| RDUP-12 | Sans session | `test_rdup_12_sans_session` | Couvert |
| RDUP-13 | Page cible inexistante | `test_rdup_13_page_cible_inexistante` (cahier : à clarifier) | Partiel |

## QM-40 — Classement (`tests/test_qm40_consulter_classement.py`)
| ID | Scénario | Test(s) pytest | Statut |
|---|---|---|---|
| RC-01 | Consulter | `test_rc01_consulter_classement` | Couvert |
| RC-02 | Aucune question close | `test_rc02_aucune_question_fermee` | Couvert |
| RC-03 | Hors du top 10 | `test_rc03_hors_du_top10` | Couvert |
| RC-04 | Égalité | `test_rc04_egalite_meme_rang` | Couvert |
| RC-05 | Mise à jour | `test_rc05_mise_a_jour_apres_question_suivante` (GET ; rafraîchissement sans rechargement = front) | Partiel |
| RC-06 | Podium | `test_rc06_rc07_classement_final_reste_visible` (données ; podium = front) | Partiel |
| RC-07 | Après la séance | idem | Couvert |
| RC-08 | Cumulé | — (commentaire dans le fichier : hors périmètre, non tranché) | Non couvert |
| RC-09 | Coupure réseau | — | Non couvert |
| RC-10 | Droits | `test_rc10_jeton_invalide`, `_sans_jeton`, `_session_inconnue`, `_non_participant_d_une_autre_session` | Couvert |

## QM-7 — Piloter une question (`tests/test_qm7_piloter_question.py`)
| ID | Scénario | Test(s) pytest | Statut |
|---|---|---|---|
| RP-01 | Démarrer | `test_rp01_demarrer_une_question` | Couvert |
| RP-02 | Répondre dans le temps | `test_rp02_repondre_dans_le_temps` | Couvert |
| RP-03 | Doublon | `test_rp03_doublon` | Couvert |
| RP-04 | Réponse tardive | `test_rp04_*` (2 tests) | Couvert |
| RP-05 | Horloge serveur | `test_rp05_horloge_serveur` | Couvert |
| RP-06 | Fin du chrono | `test_rp06_fin_du_chrono` | Couvert |
| RP-07 | Clôture anticipée | `test_rp07_cloture_anticipee` | Couvert |
| RP-08 | Points dégressifs | `test_rp08_points_degressifs` | Couvert |
| RP-09 | Classement mis à jour | `test_rp09_classement_mis_a_jour` | Couvert |
| RP-10 | Transition invalide | `test_rp10_transition_invalide`, `test_rp10_question_avant_le_demarrage_de_la_session` | Couvert |
| RP-11 | Droits | `test_rp11_droits`, `test_rp11_droits_websocket` | Couvert |
| RP-12 | Reconnexion | `test_rp12_reconnexion` (WS rouvert ; vraie coupure réseau = manuel) | Couvert |
| RP-13 | Latence | `test_rp13_latence_accuse_reception` (mesure serveur, pas smartphone) | Partiel |
| RP-14 | Fin de session | `test_rp14_fin_de_session` | Couvert |

## Synthèse
| Story | Tests | Couvert | Partiel | Non couvert |
|---|---|---|---|---|
| CU1.10 | 9 | 4 | 4 | 1 |
| CU1.7 | 14 | 13 | 0 | 1 |
| QM-15 | 14 | 11 | 2 | 1 |
| QM-16 | 10 | 9 | 1 | 0 |
| QM-21 | 14 | 11 | 2 | 1 |
| QM-24 | 15 | 13 | 1 | 1 |
| QM-26 | 16 | 16 | 0 | 0 |
| QM-29 | 11 | 8 | 2 | 1 |
| QM-30 | 13 | 11 | 2 | 0 |
| QM-40 | 10 | 6 | 2 | 2 |
| QM-7 | 14 | 13 | 1 | 0 |
