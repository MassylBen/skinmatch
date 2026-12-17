# Robot catalogue — mode d'emploi

Complète les compositions INCI et les codes-barres manquants du catalogue
SkinMatch (24 109 fiches, 10 052 compositions à obtenir).

Le contexte complet — chiffres, pièges rencontrés, règles et leur justification —
est dans **`agents/catalogue/CLAUDE.md`**. À lire avant toute modification.

## Installation

```bash
pip install -r scripts/catalogue/requirements.txt   # openpyxl, rien d'autre
python3 scripts/catalogue/bot.py tester             # 61 tests
```

## Commandes

```bash
BOT="python3 scripts/catalogue/bot.py --catalogue SKIN_MATCH_CATALOGUE_UNIFIE.xlsx"

# 1. Trancher entre plusieurs relevés d'un même produit
$BOT arbitrer compositions_a_trancher.xlsx
#    → compositions_a_trancher_REMPLI.xlsx + arbitrages.jsonl (motif par ligne)

# 2. Reporter les arbitrages dans le classeur de demandes
$BOT completer demandes_fournisseurs.xlsx --arbitrages arbitrages.jsonl

# 3. Chercher les compositions sur les sites de marque
$BOT collecter --pages pages.json --sortie candidats.jsonl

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
| Compositions récupérables sur les sites de marque | 2 000 à 2 700 (estimation, taux mesuré de 32 %) |
| À demander aux marques | ~7 500, sur 1 172 marques |
| Couverture des 50 premières marques | ~35 % du reste |

## Limite connue

`collecte.py` n'a pas pu être essayé contre de vrais sites de marque : la
session qui l'a écrit n'avait pas accès au réseau pour ces domaines. Ce qui est
testé hors ligne : l'extraction de la liste INCI dans une page, le refus du
marketing, des traductions et des listes triées, le respect de `robots.txt`, le
délai entre requêtes, le cache et la fermeture d'un hôte après un 403. Ce qui
reste à éprouver : la variété réelle du HTML des sites de marque. Commencer par
une marque, relire les candidats à la main, puis élargir.
