# Robot catalogue — mode d'emploi

Complète les compositions INCI et les codes-barres manquants du catalogue
SkinMatch (24 109 fiches, 10 052 compositions à obtenir).

Le contexte complet — chiffres, pièges rencontrés, règles et leur justification —
est dans **`agents/catalogue/CLAUDE.md`**. À lire avant toute modification.

## Installation

```bash
pip install -r scripts/catalogue/requirements.txt   # openpyxl, rien d'autre
python3 scripts/catalogue/bot.py tester             # 120 tests (OCR : apt install tesseract-ocr tesseract-ocr-fra zbar-tools)
```

## Commandes

```bash
BOT="python3 scripts/catalogue/bot.py --catalogue SKIN_MATCH_CATALOGUE_UNIFIE.xlsx"

# 1. Trancher entre plusieurs relevés d'un même produit
$BOT arbitrer compositions_a_trancher.xlsx
#    → compositions_a_trancher_REMPLI.xlsx + arbitrages.jsonl (motif par ligne)

# 2. Reporter les arbitrages dans le classeur de demandes
$BOT completer demandes_fournisseurs.xlsx --arbitrages arbitrages.jsonl
#    ou des candidats relus (seuls les ID listés passent), en reprenant une version antérieure
$BOT completer demandes_fournisseurs.xlsx --candidats candidats.jsonl --valides ids_valides.txt \
     --reprendre demandes_fournisseurs_REMPLI.xlsx --sortie demandes_v4.xlsx

# 3. Chercher les compositions sur les sites de marque
#    a) toute une marque, à partir de son sitemap (1 requête / 2 s, robots.txt respecté)
$BOT explorer --marque Nuxe --site https://www.nuxe.com \
     --demandes demandes_fournisseurs.xlsx --dossier collecte --cache .cache_pages
#    → collecte/nuxe_a_relire.xlsx (une ligne par fiche, à relire) + nuxe_candidats.jsonl
#    b) des adresses déjà connues
$BOT collecter --pages pages.json --sortie candidats.jsonl

# 3 bis. Lire des photos d'emballage (nom de fichier = ID PHA-/PRD- ou EAN, sinon code-barres lu)
$BOT photos photos_rayon/ --demandes demandes_fournisseurs.xlsx
#    → photos_a_relire.xlsx : corriger, mettre « oui », puis
$BOT photos-relues photos_a_relire.xlsx   # → photos_relues.jsonl + photos_valides.txt (pour completer)

# 3 ter. Statut commercial par le code EAN sur vidal.fr (vendu / arrêté), sans rien écrire
$BOT statuts-vidal --demandes demandes_fournisseurs.xlsx --max-pages 3000 --cache .cache_pages
#    → statuts_vidal.jsonl : une ligne par fiche dont le code-barres figure TEL QUEL sur une page VIDAL

# 4. Préparer les demandes aux marques (classeur + courriel, par marque)
$BOT demander demandes_fournisseurs.xlsx --dossier demandes_marques --marques 50

# 5. Contrôler qu'aucune colonne de Momo n'a bougé — AVANT tout renvoi
$BOT verifier compositions_a_trancher.xlsx compositions_a_trancher_REMPLI.xlsx
```

`pages.json` attendu par `collecter` :

```json
[{"id": "PHA-3337875597425", "url": "https://marque.fr/produit",
  "libelle": "Crème hydratante 50 ml", "marque": "Marque"}]
```

## Ce que le robot ne fait pas

Il n'écrit jamais une composition qu'une règle ne justifie pas. `collecter` rend
des **candidats** : ils ne deviennent des compositions que s'ils viennent du
site de la marque (source officielle) ou si deux sources indépendantes
concordent. Tout le reste part en demande à la marque.

Sur le lot de référence de 333 arbitrages, il en tranche 129 et en laisse 204
vides. C'est le réglage voulu : une case vide coûte un courriel, une
composition fausse arrive devant une utilisatrice allergique.

## Résultats attendus

| Poste | Volume |
|-------|--------|
| Arbitrages tranchés | 129 / 333 |
| Compositions récupérables sur les sites de marque | 300 à 900 (mesuré : 36 validées + 31 à vérifier sur 551 fiches de 4 marques) |
| À demander aux marques | plus de 9 000, sur 1 172 marques |
| Couverture des 50 premières marques | ~35 % du reste |

## Essai réel (18 décembre 2026)

| Marque | Fiches sans composition | Attribuées | Validées après relecture | À vérifier |
|--------|------------------------:|-----------:|-------------------------:|-----------:|
| NUXE | 169 | 7 | 7 | 0 |
| Caudalie | 116 | 33 | 17 | 16 |
| Clarins | 168 | 27 | 12 | 15 |
| Uriage | 98 | 0 | 0 | 0 |
| **Total** | **551** | **67** | **36** | **31** |

Les 36 validées sont reportées dans le classeur v4 (`completer --candidats`).

Chaque attribution a été relue à la main ; les erreurs trouvées sont devenues
des règles et des tests (tableau des pièges dans `agents/catalogue/CLAUDE.md`).
Après correction, aucune attribution fausse connue.

## Limites connues

- Un site de marque ne montre que la gamme actuelle : beaucoup de fiches sans
  composition n'y ont aucune page (indice d'arrêt, pas une preuve).
- Sites rendus en JavaScript (uriage.com) : la composition vient de
  `api.uriage.com`, que l'environnement n'autorise pas ; même rendue dans un
  navigateur, la page reste vide.
- Sites protégés contre les robots (L'Occitane : défi DataDome sur chaque fiche,
  chemin interdit par son robots.txt ; EUR-Lex : page de défi) : le robot
  s'arrête, on ne contourne pas. Marque en demande.
- VIDAL ne donne pas la composition, seulement le statut ; et seulement pour les
  fiches dont le code-barres y figure : les autres restent « inconnu ».
- La composition relevée est la formule actuelle ; une fiche ancienne peut
  désigner la précédente. La colonne « Points à vérifier » signale les relances
  visibles dans le titre de la page, pas toutes.
- L'OCR n'a été éprouvé que sur des photos fabriquées (27/27, 32/32, 27/27,
  27/27 ingrédients) : une vraie photo de rayon (reflets, courbure) demandera
  plus de relecture. Rien n'est écrit sans « oui » humain.
- L'absence d'un produit sur le site de sa marque est un indice d'arrêt, pas une
  preuve : aucune fiche n'est marquée `deprecated` sur ce motif.
