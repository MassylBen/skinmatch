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

Sur les 28 marques dont le site **a** été exploité, le taux historique est de
32 % (1 547 / 4 763). **Ce chiffre ne se transpose PAS au reste** : mesuré sur
de vrais sites le 18 décembre 2026 (commande `explorer`, relecture manuelle de
chaque attribution) :

| Marque | Fiches sans composition | Attribuées | Validées après relecture | À vérifier | Pourquoi si peu |
|--------|------------------------:|-----------:|-------------------------:|-----------:|-----------------|
| NUXE | 169 | 7 | 7 | 0 | 152 fiches sans page proche (Bio Beauté, Aroma Perfection, autobronzants) : **indice** d'arrêt, non prouvé |
| Caudalie | 116 | 33 | 17 | 16 | gamme Resveratrol relancée, laits devenus « Lait d'amande », coquilles dans 3 listes du site |
| Clarins | 168 | 27 | 12 | 15 | relances annoncées (« à la Niacinamide », « [Advanced] »), abréviations non élucidées |
| Uriage | 98 | 0 | 0 | 0 | site en JavaScript : la composition n'est pas dans le HTML reçu |
| **Total** | **551** | **67 (12 %)** | **36 (7 %)** | **31** | |

Les 36 validées sont reportées dans `demandes_fournisseurs_v4.xlsx` (source :
« site officiel de la marque — URL ; relevé le 2026-12-18 ; robot catalogue, relu »).

Probable raison de fond : un site de marque ne montre que la gamme **actuelle**,
dont les compositions sont déjà presque toutes au catalogue. Les fiches qui
manquent sont *peut-être* d'anciennes références, mais l'absence d'une page n'est
qu'un indice : seule une source de statut (VIDAL, la marque, l'emballage en
rayon) le prouve. Ne jamais marquer une fiche `deprecated` sur ce seul motif.

Estimation corrigée : **300 à 900 compositions** au mieux par le robot sur les
10 052, en supposant le site lisible (ni JavaScript, ni refus d'accès), ce qui
n'est pas le cas de toutes les marques. **La demande aux marques reste le levier
principal** : plus de 9 000 compositions.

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
| **Nom de gamme pris pour un nom de produit** — « Rêve de Miel » couvre baume lèvres, crème mains, gel douche | simulation NUXE : une page « Baume lèvres » attribuée à 16 fiches | type de produit ET zone identiques des deux côtés (`TYPES`, `ZONES`) |
| **Le mot manquant est celui qui distingue** — premier passage réel nuxe.com : 7 attributions fausses sur 18 | « Baume **Prodig**ieux » → baume Rêve de Miel ; « Lait corps **pêche/caramel** » → lait apaisant ; « **Bio** Beauté » → Crème fraîche | TOUS les mots du libellé doivent se retrouver dans le titre de la page (`COUVERTURE_FICHE_MIN = 1.0`) |
| **Marketing avant la liste, sous le même intitulé** | nuxe.com : « Principaux actifs d'origine naturelle dont : 7 huiles… INGREDIENTS : COCO-CAPRYLATE… » | un intitulé à l'intérieur du bloc : on ne garde que ce qui le suit |
| **Pied de page accolé à la composition** — la conversion HTML → texte supprime les lignes vides | nuxe.com : compositions finissant par « Ajouter au panier… J'accepte la politique de protection des données » | une liste tient en un paragraphe (`_premier_paragraphe`) ; plus de 12 mots dans un « ingrédient » = une phrase, refus |
| **Ancienne formule** — le site ne montre que l'actuelle | « CR CORPS ULTRA-RECONF **NF** » et la même sans NF | la fiche sans « NF » est écartée quand une autre porte la mention |
| **Coffret** — plusieurs produits, aucune page unique | « REVE MIEL GEL SURG**+**CR CORPS 2X400 » | `+`, coffret, kit, routine, set : refus |
| **Référence interne de formule** dans la liste | nuxe.com « [N6403/A] », caudalie.com « (290/022) », clarins.fr « [V3237B1] » | retirée du texte, conservée à part (`reference_formule`) : elle date la formule |
| **Liste coupée au milieu d'un nom** | caudalie.com : « …COPOLYMER, CETYL » / « ALCOHOL, SILICA… » : liste tronquée à 9 ingrédients sur 41 | deux lignes en capitales sans point final : on recolle (`_en_capitales`) |
| **Points comme séparateurs** | clarins.fr : « AQUA/WATER/EAU. GLYCERIN. BETAINE. » lu comme un seul ingrédient : 10 pages recevables sur 390, 125 après correction | `_separateur_point`, seulement si les points dominent et qu'il n'y a presque pas de virgules |
| **Virgule d'un préfixe chimique** | « 1,2-HEXANEDIOL » compté pour deux ingrédients | `SEPARATEUR` épargne « 1,2- », « 1,2,6- », mais pas « 441,000 ppm » ni « CI 77,891 » (sinon 3 des 129 arbitrages changent) |
| **Jour / nuit abrégés en une lettre** | clarins.fr : « NUTR-LUM **JR** » → crème de **nuit** ; « MULTI-ACTIVE **N** » → crème de **jour** | J, JR, N lus côté fiche seulement ; « nuit » doit figurer des deux côtés ou d'aucun |
| **Type de peau abrégé** | « EXTRA-FIRMING NUIT CR **PS** » → page « …-toutes-peaux » ; « MULTI-INTENSIVE NUIT » → page « Peaux Très Sèches » | PS, PN, PMG, TP, PTS lus côté fiche ; l'adresse de la page sert à contredire, jamais seule à refuser |
| **Teinte de maquillage** | 4 teintes de « BB SKIN DETOX » (00, 01L, 02M, 03D) → une seule liste | produit de teint + code de teinte : la page doit nommer la teinte |
| **Relance de gamme** : la page montre la nouvelle formule | « Multi-Active **à la Niacinamide** », « Bright Plus **[Advanced]** », « Masque-crème **à la Centella** » | pas de refus automatique ; colonne « Points à vérifier » du classeur de relecture |
| **Coquilles sur le site de la marque lui-même** | caudalie.com : « AQUAMATER/EAU », « GLYCERYI STEARATE », « POLYGLYCERIL-4 » | signalées dans « Points à vérifier » : corriger d'après l'emballage, ne jamais recopier |
| **Site rendu en JavaScript** | uriage.com : 21 Ko de HTML, aucun ingrédient, 0 page sur 114 ; dans Chromium, la page appelle `api.uriage.com` (non autorisé) | marque en demande, ou autoriser `api.uriage.com` et lire l'API |
| **Site protégé contre les robots** | fr.loccitane.com : chaque fiche renvoie vers un défi DataDome (`/on/demandware.store/…`, interdit par robots.txt) ; eur-lex.europa.eu : réponse 202 vide (défi) | **on s'arrête, on ne contourne pas** (pas de faux navigateur) : marque en demande |
| **VIDAL : deux codes par présentation** | « Code 13 » (ACL, 3401…) et « Code EAN » sur la même présentation | `vidal.presentations` garde tous les codes ; une présentation va de son en-tête au suivant, jamais au-delà |
| **VIDAL : statut par le nom** | « WATER LIP STAIN 3G » (pharmacie) = « Eau à lèvres T/7ml » (VIDAL) sous le même code | le statut ne s'établit **que** par le code-barres ; le nom sert seulement à choisir les pages à lire |
| **INCI seulement dans le JSON-LD** | Caudalie Resveratrol-Lift : liste absente du HTML visible, présente dans `<script type="application/ld+json">` | `blocs_json_ld` lit schema.org avant le texte |
| **Nom de gamme seulement dans l'adresse** | le titre de page omet la gamme, l'URL la contient | les mots du segment produit de l'URL comptent pour la couverture du libellé |
| **« SPF50+ » pris pour un coffret** | le « + » d'un indice solaire déclenchait la règle « plusieurs produits » | `PLUSIEURS_PRODUITS` ignore un « + » précédé d'un chiffre |
| **Accord de variante** | « bronzant » / « bronzante » jugés différents | comparaison après `rstrip('es')` |
| **Libellé sans zone = visage** | « VINOPERFECT CR JR EC A-TAC » attribué à une crème **mains** | refus si la page vise une autre zone que le visage, sauf si tout le reste du libellé concorde |
| **« NT » = nuit** | abréviation de libellé parapharmacie | `NUIT_FICHE` reconnaît nuit/night/nt/n |
| **Nouvelle formule annoncée** | « nouvelle formule », « nouvelle gamme » sur la page | signalé dans « Points à vérifier », jamais validé d'office |
| **OCR : lignes vides parasites** | Tesseract coupait la liste à la première ligne vide (5/27 ingrédients) | on ne s'arrête sur une ligne vide que si la liste finit par un point |
| **Ligne vide dans le classeur** | `completer` aurait décalé les reports | garde-fou `catalogue.nombre_de_lignes` : refus si le nombre de lignes change |

## Outils

| Fichier | Rôle |
|---------|------|
| `inci.py` | normalisation, appariement, quasi-homonymes, lexique, qualité d'une transcription, nettoyage avant écriture |
| `codes_barres.py` | clé de contrôle, préfixes GS1, codes magasin, préfixes fabricant par marque |
| `catalogue.py` | lecture des classeurs, lexique INCI, écriture sans écrasement, contrôle d'intégrité |
| `verification.py` | les règles R0–R4, les garde-fous, la transposabilité entre formats |
| `collecte.py` | récupération des pages (robots.txt, délai, cache), extraction de la liste INCI, rapprochement page ↔ fiche |
| `demandes.py` | dossiers de demande aux marques (classeur + courriel, avec « toujours commercialisé ? ») |
| `vidal.py` | statut commercial par le code EAN sur vidal.fr : lecture des présentations, choix des pages par marque, statut « commercialisé » / « arrêté » |
| `photos.py` | lecture des photos d'emballage : OCR Tesseract (eng+fra), code-barres zbarimg, liste INCI, suggestions de coquilles (jamais de correction automatique) |
| `bot.py` | orchestrateur en ligne de commande |
| `tests/test_moteur.py` | 120 tests de non-régression, bâtis sur les pièges ci-dessus |

## Workflow obligatoire

1. Lire le fichier cible EN ENTIER.
2. Vérifier `TASKS.md` : personne d'autre ne travaille dessus.
3. Modifier uniquement `scripts/catalogue/`.
4. `python3 scripts/catalogue/bot.py tester` → **120/120**.
5. Si un seuil ou une heuristique d'appariement a bougé : **relancer la
   comparaison au lot des 333 arbitrages** et justifier chaque écart, ligne par
   ligne. Un écart non expliqué est une régression.
6. Mettre à jour `TASKS.md`.

## Procédure de collecte

1. `bot.py explorer --marque M --site URL` (toute une marque, depuis son
   sitemap) ou `bot.py collecter --pages pages.json` (adresses connues) → des
   **candidats**. Un candidat n'est pas une composition validée : relire
   `<marque>_a_relire.xlsx` ligne à ligne (libellé contre titre de la page,
   début et fin de la liste, colonne « Points à vérifier »).
2. Un candidat devient une composition si, et seulement si : il vient du site
   de la marque (source officielle), ou deux sources indépendantes concordent
   (`R3`).
3. Tout le reste part en demande : `bot.py demander`, marques les plus lourdes
   d'abord.
4. Statut commercial : `bot.py statuts-vidal --demandes …` → `statuts_vidal.jsonl`.
   « arrêté » seulement si toutes les présentations au même code sont supprimées ;
   une fiche arrêtée part dans l'onglet « Plus commercialisés » de Momo, après relecture.
5. Photos d'emballage : `bot.py photos DOSSIER --demandes …` → `photos_a_relire.xlsx` ;
   la relecture humaine corrige et met « oui » ; `bot.py photos-relues` ne garde
   que les lignes identifiées, recevables, sans coquille et validées.
6. Report : `bot.py completer … --candidats X.jsonl --valides ids.txt` (seuls les
   ID relus passent ; `--reprendre` remet les valeurs d'une version antérieure).
7. Avant renvoi à Momo : `bot.py verifier source.xlsx rempli.xlsx` →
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
