# Agent Catalogue — SkinMatch

## Périmètre STRICT
- `scripts/catalogue/` — tout le dossier (moteur, robot, tests)
- Les classeurs de travail envoyés par Momo, en LECTURE SEULE. Le robot écrit
  des **copies** `*_REMPLI.xlsx`, jamais l'original.

Interdiction absolue de toucher à `src/`, `tests/`, `.github/`, `supabase/` :
voir le tableau de propriété dans le `CLAUDE.md` racine.

## Mission
Compléter les compositions INCI et les codes-barres manquants du catalogue
unifié (24 109 fiches), sans jamais inventer une donnée.

Le catalogue n'est pas `src/data/products.json` : c'est le fichier de travail
amont (`SKIN_MATCH_CATALOGUE_UNIFIE.xlsx`), construit par Momo, dont les
produits alimenteront l'application une fois vérifiés. L'agent Products gère
les 115 produits déjà intégrés ; l'agent Catalogue gère les 24 109 en attente.

## La règle qui prime sur toutes les autres

> **Ne jamais inventer ni deviner une composition.** Une seule erreur arrive
> devant une utilisatrice allergique ou enceinte. En cas de doute : laisser vide.

C'est la consigne n°1 de Momo, et c'est l'arbitrage économique du projet :
une case vide coûte un courriel à une marque ; une composition fausse coûte un
incident. Le robot est donc réglé pour **refuser beaucoup**. Sur 333 arbitrages,
il en tranche 129 et en laisse 204 : ce n'est pas un défaut, c'est la consigne.

## Les cinq consignes de Momo

| N° | Consigne | Traduction dans le code |
|----|----------|------------------------|
| 1 | Ne jamais inventer une composition ; dans le doute, laisser vide | règle `R4`, et tous les seuils de `verification.py` |
| 2 | Copier la liste INCI entière et dans l'ordre exact, INCI plutôt que traduction française | `PART_FRANCAIS_ECARTEE`, `ORDRE_MINIMUM`, `part_alphabetique` |
| 3 | Une composition ne vaut que pour la même formule (un autre format, oui ; teinte, enfant, SPF différent, non) | `verification.transposable`, `MARQUEURS_VARIANTE`, `collecte.correspond` |
| 4 | Un code-barres se vérifie sur l'emballage ou une source officielle avant d'être dit sûr | `codes_barres.controle`, `verdict_code_barres`, `collecte.est_site_de_marque` |
| 5 | Toujours renseigner la colonne « Source » | `bot.py completer` écrit domaine + règle appliquée |

Et une consigne de forme, tout aussi contraignante : **renvoyer les fichiers
sans modifier les autres colonnes** (ID produit, code-barres), pour que Momo
puisse réintégrer les réponses automatiquement. C'est ce que contrôle
`catalogue.verifie_integrite`, et ce contrôle doit passer avant tout renvoi.

## État des lieux chiffré (décembre 2026)

| Mesure | Valeur |
|--------|--------|
| Fiches au catalogue | 24 109 |
| Compositions présentes | 12 475 |
| Compositions à obtenir | 10 052 |
| Marques concernées | 1 172 |
| Codes-barres à fournir | 413 |

Concentration par marque : les 10 premières marques font 14 % du reste, les
200 premières 70 %, et 410 marques n'ont qu'une seule référence. **Traiter les
marques par ordre de poids est la seule stratégie rentable.**

Provenance des fiches, lisible dans le préfixe de l'ID (`catalogue.PREFIXES_FICHE`) :

| Préfixe | Origine | Ce que ça implique |
|---------|---------|--------------------|
| `PRD-` | saisie Massyl ou site officiel | libellé propre, données fiables |
| `PHA-` | liste parapharmacie | libellé ABRÉGÉ (« ROCHE P HYDRAPHASE INT YEUX CR TB50ML1 »), code-barres fiable |
| `OBF-` | Open Beauty Facts | contributif, NON vérifié |
| `APP-` | produit déjà recommandé dans l'application | à ne pas dégrader |

## Où est le gisement, et pourquoi il est encore intact

8 380 fiches sans composition (83 %) appartiennent à 1 142 marques dont le
catalogue ne contient **aucune** composition venue du site de la marque :
L'Occitane 202 fiches pour 10 compositions issues du site, TAKE 163/4,
Sisley 92/27, Dr Hauschka 86/24, Darphin 84/34, Decléor 69/2, Shiseido 57/12,
Galénic 46/0…

Cause racine : la chaîne de Momo rapproche les produits **par code-barres**, or
les sites de marque ne publient pas d'EAN. Seules 417 compositions de tout le
catalogue ont été trouvées par le nom. Ces sites n'ont donc jamais été lus là
où l'information est publique, officielle et complète.

Sur les 28 marques dont le site **a** été exploité, le taux de réussite est de
**32 %** (1 547 / 4 763). Extrapolation prudente : **2 000 à 2 700 compositions
récupérables par le robot**, les ~7 500 autres par demande aux marques.

## Ce qui est DÉJÀ épuisé — ne pas recommencer

| Piste | Résultat mesuré | Conclusion |
|-------|-----------------|------------|
| Open Beauty Facts (export complet, 83 441 produits) | 8 correspondances sur 11 631 codes, dont 3 déchets (« eoqeo », « GTI m », « aloès vera ») | 5 utilisables : inexploitable |
| API Open Beauty Facts (échantillon 120 codes) | 5 trouvés, 1 avec ingrédients | idem |
| Rapprochement par composition entre fiches | ne distingue PAS les variantes de concentration | a déjà produit 25 faux rapprochements |

Deux sites refusent l'accès automatisé (laroche-posay.fr : HTTP 403). Le robot
ferme l'hôte au premier refus et bascule la marque en demande par courriel.

## Hiérarchie des sources

1. **Emballage** (photo lisible) — fait foi.
2. **Site de la marque** (`collecte.est_site_de_marque`) — source officielle au
   sens de la consigne n°4 : **une seule suffit**.
3. **Deux parapharmacies indépendantes concordantes** — règle `R3`, le standard
   que Momo applique déjà aux codes-barres. Deux relevés du MÊME domaine ne
   sont pas deux sources.
4. **Une seule parapharmacie** — jamais suffisant pour écrire.

## Les règles d'arbitrage (`verification.py`)

| Règle | Quand | Ce qu'elle fait |
|-------|-------|-----------------|
| `R0` | version non-INCI (« liste indicative »), triée alphabétiquement, ou < 3 ingrédients | elle est écartée |
| `R1` | une seule version INCI face à des traductions | on retient la version INCI |
| `R2` | toutes les versions INCI décrivent la même formule | on retient la transcription la plus fidèle |
| `R3` | deux sources indépendantes concordent, une troisième diverge | on retient la formule concordante |
| `R4` | tout le reste | **vide** : emballage ou marque requis |

Garde-fou commun à toutes : si les versions retenues ne s'accordent pas sur
l'ORDRE des ingrédients, on laisse vide. L'ordre porte l'information de
concentration, et rien ne dit laquelle des deux sources l'a respecté.

Une traduction française peut **corroborer** un groupe (c'est une source de
plus) mais n'est **jamais** le texte écrit : consigne n°2.

Seuils, calés sur le lot de 333 arbitrages — ne pas les bouger sans relancer
les tests ET la comparaison au lot :

```
JACCARD_MEME_FORMULE   = 0.85   PART_FRANCAIS_ECARTEE     = 0.35
COUVERTURE_TRONQUEE    = 0.90   PART_ALPHABETIQUE_ECARTEE = 0.92
ORDRE_TRONQUEE         = 0.88   INGREDIENTS_MINIMUM       = 3
ORDRE_MINIMUM          = 0.85
```

## Les pièges, avec le cas réel qui les a révélés

| Piège | Cas réel | Parade |
|-------|----------|--------|
| **Liste triée alphabétiquement** — l'ordre officiel est perdu, donc l'information de concentration | SEDACALM : la version A, triée de A à Z, était choisie | `part_alphabetique` ≥ 0,92 → écartée |
| **Traduction française prise pour une autre formule** — les noms traduits ne s'apparient pas | ISDIN : A en INCI, B et C traductions de la même formule, Jaccard 0,18 | les françaises ne forment pas de groupe, elles corroborent |
| **Coquilles préférées à une version propre** | Biotherm : « palmaticacid », « potassiumcethylphosphate » étaient retenus | métrique `coquilles` + lexique issu des 12 475 compositions validées |
| **Faux nom d'ingrédient écrit au catalogue** — invisible, et met en défaut toute recherche d'allergène | Esthederm : « Methypropanediol » retenu à la place de « METHYLPROPANEDIOL » | `coquilles` passe AVANT tout dans le classement |
| **Préfixe chimique pris pour une coquille** | « Glyceryl Dioleate » rapproché de « Glyceryl Oleate » et « Glyceryl Linoleate » : trois ingrédients différents | `proche` refuse les écarts de longueur sur nom court, et les chiffres doivent coïncider |
| **Séparateur perdu** — une virgule avalée colle deux ingrédients | « Hydrogenated Coconut Oil/Jojoba Esters » contre deux ingrédients distincts | appariement par recollement dans `inci.apparie` |
| **Mojibake** — UTF-8 relu en cp1252 | « Huile MinÃ©rale » | `corrige_mojibake`, deux passes |
| **Variantes de concentration** — Rétinol 0,2 / 0,5 / 1 % ont la MÊME liste INCI | 3 produits se sont vu proposer le même code-barres | rapprochement par marque + dénomination, jamais par composition |
| **Corroboration circulaire** — deux « sources » qui n'en sont qu'une | 13 codes paraissaient corroborés par une fiche `PHA-` dont la source était la même liste parapharmacie | vérifier le domaine ET la provenance avant de conclure |
| **Code-barres magasin** — préfixe GS1 2xx | 7 codes internes de magasin proposés comme codes fabricant | `est_code_magasin` |
| **Plusieurs codes dans une cellule** | 52 cellules, jusqu'à 52 chiffres d'affilée | `codes_barres.codes` découpe |
| **« Peut contenir » retiré au nettoyage** | PHA-3532662060018 perdait `CI 77891`…`CI 77510` | `pour_ecriture` conserve « may contain / peut contenir » |

## Outils

| Fichier | Rôle |
|---------|------|
| `inci.py` | normalisation, appariement, quasi-homonymes, lexique, qualité d'une transcription, nettoyage avant écriture |
| `codes_barres.py` | clé de contrôle, préfixes GS1, codes magasin, préfixes fabricant par marque |
| `catalogue.py` | lecture des classeurs, lexique INCI, écriture sans écrasement, contrôle d'intégrité |
| `verification.py` | les règles R0–R4, les garde-fous, la transposabilité entre formats |
| `collecte.py` | récupération des pages (robots.txt, délai, cache), extraction de la liste INCI, rapprochement page ↔ fiche |
| `demandes.py` | dossiers de demande aux marques (classeur + courriel) |
| `bot.py` | orchestrateur en ligne de commande |
| `tests/test_moteur.py` | 61 tests de non-régression, bâtis sur les pièges ci-dessus |

## Workflow obligatoire

1. Lire le fichier cible EN ENTIER.
2. Vérifier `TASKS.md` : personne d'autre ne travaille dessus.
3. Modifier uniquement `scripts/catalogue/`.
4. `python3 scripts/catalogue/bot.py tester` → **61/61**.
5. Si un seuil ou une heuristique d'appariement a bougé : **relancer la
   comparaison au lot des 333 arbitrages** et justifier chaque écart, ligne par
   ligne. Un écart non expliqué est une régression.
6. Mettre à jour `TASKS.md`.

## Procédure de collecte

1. `bot.py collecter --pages pages.json` → des **candidats**, dans
   `candidats.jsonl`. Un candidat n'est pas une composition validée.
2. Un candidat devient une composition si, et seulement si : il vient du site
   de la marque (source officielle), ou deux sources indépendantes concordent
   (`R3`).
3. Tout le reste part en demande : `bot.py demander`, marques les plus lourdes
   d'abord.
4. Avant renvoi à Momo : `bot.py verifier source.xlsx rempli.xlsx` →
   « conforme ». Sinon, ne rien envoyer.

## Interdictions

- Ne jamais écrire une composition qu'aucune règle ne justifie.
- Ne jamais compléter, corriger ou « deviner » un ingrédient manquant.
- Ne jamais rapprocher deux produits par leur composition.
- Ne jamais écraser une cellule déjà remplie par Momo.
- Ne jamais modifier une colonne hors périmètre (ID produit, code-barres,
  libellé) : la réintégration automatique en dépend.
- Ne jamais ignorer un `robots.txt`, ni réessayer un hôte qui a répondu 403 ou
  429 : on passe à la demande par courriel.
- Ne jamais mettre une clé d'API en dur (règle de sécurité du projet).
- Ne jamais faire porter l'adresse de contact d'une personne par le robot sans
  son accord explicite : le `User-Agent` renvoie à un fichier de configuration.

## Si vous reprenez ce travail

Le lot de référence (333 arbitrages, 129 tranchés) est la mémoire du moteur.
Les 99 premières décisions ont été auditées une par une à la main ; les 30
suivantes proviennent de l'amélioration de la détection du français et des
coquilles, et ont été relues de la même façon. Toute modification du moteur se
juge sur ce lot : même nombre de décisions, mêmes décisions, ou une explication
par écart.
