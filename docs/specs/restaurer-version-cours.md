# Restaurer une version de cours

Résumé du cahier de recette de Zeki (03/12/2026, sprint 2) :
`Cahier de recette - Restaurer une version de cours.pdf`. Dev back : Marvin.

> En tant qu'enseignant, je restaure une ancienne version d'un de mes cours afin de revenir
> à un état antérieur du PDF et de ses quiz.

## Endpoint

| Méthode | Chemin | Succès |
|---|---|---|
| POST | `/api/cours/{idCours}/versions/{idVersion}/restore` | 200 : `CoursDetail` (même DTO que `GET /api/cours/{id}`, enrichi de `origine` et `idVersionSource`) |

Contrôles, dans l'ordre (comme QM-17) : pas d'auth → 401 ; cours inconnu → 404
`COURS_INTROUVABLE` ; cours d'un autre enseignant → 403 `ACCES_REFUSE` ; cours en séance → 409
`COURS_VERROUILLE` ; version inconnue ou d'un autre cours → 404 `VERSION_INTROUVABLE` ; version
déjà courante → 409 `VERSION_DEJA_COURANTE`.

## Décisions prises faute d'arbitrage de l'équipe (cahier de recette §3)

Le cahier de recette lui-même liste ces points comme non tranchés. Faute de retour de
l'équipe, voici ce qui a été implémenté — **à relire avant de merger** :

1. **Limite de 3 versions** : appliquée aux *deux* flux de création de version
   (`nouvelle_version` **et** `restaurer_version`), pas seulement à la restauration. Le cahier
   de recette dit « au plus 3 versions par cours » sans le restreindre à la restauration, et le
   laisser valoir uniquement pour `restaurer_version` aurait rendu l'invariant faux dès qu'on
   importe une 4ᵉ version par la voie normale (QM-17). Aucun test QM-17 existant ne crée plus de
   2 versions, donc ce changement ne casse rien d'observable aujourd'hui.
2. **Routes et identifiants** : conservé `/api/cours` avec des entiers (le code existant), pas
   `/api/courses` avec des UUID (le dossier de conception de Cai Luc). Un id mal formé ne « fuit »
   pas en 422 brut de FastAPI comme le redoutait le §3 : le gestionnaire `RequestValidationError`
   de l'équipe (`app/exceptions.py`) le ramène déjà à 400 `VALIDATION`, comme pour n'importe quelle
   autre route. Vérifié par `test_rr10_identifiant_mal_forme`.
3. **Panne serveur** : 503 `BDD_INDISPONIBLE` (cohérent avec QM-17 / sprint 1), pas 500.

## Modification de schéma (accord obtenu avant de coder)

`course_versions` gagne 3 colonnes additives (`app/database.py`) :
- `origin` (`'IMPORT'` | `'RESTAURATION'`)
- `source_version_id` (quelle version a été restaurée, `ON DELETE SET NULL`)
- `pdf_version_number` (quelle version lit réellement le fichier `v{n}.pdf` sur le volume)

Restaurer **ne réécrit aucun fichier PDF** : la copie partage le fichier de sa source
(`pdf_version_number` recopié). C'est ce qui rend RR-05 possible sans dupliquer le PDF à chaque
restauration. Une purge ne supprime le fichier que si `pdf_version_number` n'est plus référencé
par aucune version restante (`CourseRepository.count_versions_using_pdf`).

## Règles de gestion

- La purge (au-delà de 3 versions) supprime uniquement la ligne `course_versions` la plus
  ancienne ; `ON DELETE CASCADE` ne retire que ses `insertions`, jamais les `quizzes` (qui
  appartiennent au cours, pas à une version).
- Les numéros de version ne sont jamais réutilisés : toujours `max(version_number) + 1`, purges
  comprises.
- Tout ou rien : création de la version + recopie des insertions + purge éventuelle dans une
  seule transaction ; la suppression du fichier PDF (si plus référencé) n'a lieu qu'après le
  COMMIT.

## Tests de recette → pytest (`tests/test_restaurer_version_cours.py`)

| Recette | Test |
|---|---|
| RR-01 Restaurer avec 2 versions | `test_rr01_restaurer_avec_deux_versions` |
| RR-02 Restaurer avec 3 versions | `test_rr02_restaurer_avec_trois_versions_purge_la_plus_ancienne` |
| RR-03 Annuler une restauration | `test_rr03_annuler_une_restauration` |
| RR-04 La purge épargne les quiz | `test_rr04_la_purge_epargne_les_quiz` |
| RR-05 Fichier PDF partagé | `test_rr05_fichier_pdf_partage_non_efface` |
| RR-06 Numérotation | `test_rr06_numerotation_jamais_reutilisee` |
| RR-07 Restaurer la version courante | `test_rr07_restaurer_la_version_courante` |
| RR-09 Une seule version | `test_rr09_une_seule_version_restaure_quand_meme_refuse` |
| RR-10 Droits et données | `test_rr10_identifiant_mal_forme`, `test_rr10_version_d_un_autre_cours`, `test_rr10_cours_d_un_autre_enseignant`, `test_rr10_sans_jeton`, `test_rr10_cours_introuvable` |
| RR-11 Erreur base | `test_rr11_panne_base_pendant_la_transaction` |

RR-08 (annuler la confirmation) est un comportement front pur : aucun appel n'est envoyé, rien
à tester côté back.
