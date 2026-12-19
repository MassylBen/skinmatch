#!/usr/bin/env python3
"""
Agent Catalogue — Lecture et écriture des classeurs de Momo

Quatre classeurs circulent entre Momo et Massyl :

  SKIN_MATCH_CATALOGUE_UNIFIE.xlsx   référence, en lecture seule (refaite à
                                     chaque lot par tools/fusion_catalogue.py)
  demandes_fournisseurs.xlsx         le travail principal
  compositions_a_trancher.xlsx       deux sources, deux compositions
  MASSYL_codes_barres_a_corriger.xlsx  codes-barres partagés par erreur

Règle d'écriture : on ne touche QUE les colonnes à remplir. Les colonnes
ID produit et Code-barres servent à réintégrer les réponses dans le catalogue ;
les modifier casse la réintégration.
"""
import os
import shutil
from collections import Counter, defaultdict

import openpyxl

import codes_barres as cb

# ── Emplacement des colonnes à remplir (1 = colonne A) ────────────────────────

COLONNES_A_REMPLIR = {
    'demandes_fournisseurs': {
        'Compositions manquantes': {'composition': 7, 'source': 8},
        'Plus commercialisés': {'composition': 6},
        'Codes-barres à fournir': {'code_verifie': 6},
    },
    'compositions_a_trancher': {
        'À trancher': {'choix': 11},
    },
    'codes_barres_a_corriger': {
        'Codes-barres à corriger': {'reponse': 9},
    },
}

CATALOGUE_FEUILLE = 'Catalogue'
COL_INCI = 'Liste INCI complète (ordre officiel)'
COL_SOURCE_INCI = 'Source INCI'
COL_EAN = 'EAN/GTIN'
COL_MARQUE = 'Marque'
COL_NOM = 'Nom officiel'
COL_LIBELLE = 'Libellé parapharmacie'
COL_ID = 'ID produit'
COL_FORMAT = 'Formats / contenances'

# Préfixes d'identifiant, par provenance de la fiche
PREFIXES_FICHE = {
    'PRD-': 'fiche Massyl (saisie à la main ou site officiel)',
    'PHA-': 'liste parapharmacie (libellé abrégé, code-barres fiable)',
    'OBF-': 'Open Beauty Facts (contributif, non vérifié)',
    'APP-': 'produit déjà recommandé dans l\'application',
}

OCCURRENCES_MIN_LEXIQUE = 3
PART_FRANCAIS_HORS_LEXIQUE = 0.35


def lis_feuille(chemin, feuille):
    """Rend (en-têtes, lignes) où chaque ligne est un dict colonne → valeur."""
    classeur = openpyxl.load_workbook(chemin, read_only=True, data_only=True)
    onglet = classeur[feuille]
    iterateur = onglet.iter_rows(values_only=True)
    entetes = [str(v) if v is not None else '' for v in next(iterateur)]
    lignes = []
    for brut in iterateur:
        if brut is None or all(v is None for v in brut):
            continue
        lignes.append(dict(zip(entetes, brut)))
    classeur.close()
    return entetes, lignes


def nombre_de_lignes(chemin, feuille):
    """Dernière ligne non vide de la feuille, en-tête compris."""
    classeur = openpyxl.load_workbook(chemin, read_only=True, data_only=True)
    derniere = 0
    for numero, brut in enumerate(classeur[feuille].iter_rows(values_only=True), start=1):
        if brut is not None and any(v is not None for v in brut):
            derniere = numero
    classeur.close()
    return derniere


def lis_classeur(chemin):
    """Rend {nom de feuille: lignes}."""
    classeur = openpyxl.load_workbook(chemin, read_only=True, data_only=True)
    noms = classeur.sheetnames
    classeur.close()
    return {nom: lis_feuille(chemin, nom)[1] for nom in noms}


class Catalogue:
    """Le catalogue unifié, avec les index dont les contrôles ont besoin."""

    def __init__(self, chemin):
        self.chemin = chemin
        _, self.lignes = lis_feuille(chemin, CATALOGUE_FEUILLE)
        self.par_id = {l[COL_ID]: l for l in self.lignes if l.get(COL_ID)}

        self.par_code = defaultdict(list)
        for ligne in self.lignes:
            code = cb.chiffres(ligne.get(COL_EAN))
            if code:
                self.par_code[code].append(ligne)

        self.prefixes = cb.prefixes_par_marque(
            (l.get(COL_MARQUE), l.get(COL_EAN)) for l in self.lignes)

        self.lexique = self._construis_lexique()

    def _construis_lexique(self):
        """Vocabulaire INCI tiré des compositions déjà validées.

        Un ingrédient vu dans au moins trois compositions du catalogue est une
        écriture INCI acceptable ; un ingrédient vu nulle part ailleurs est
        presque toujours une faute de frappe du site qui l'a publié.

        Les compositions traduites en français sont écartées : sans cela,
        « acide stéarique » finirait par passer pour une écriture INCI valable.
        """
        import inci
        compteur = Counter()
        for ligne in self.lignes:
            composition = ligne.get(COL_INCI)
            if not isinstance(composition, str) or not composition.strip():
                continue
            if inci.part_de_francais(composition) >= PART_FRANCAIS_HORS_LEXIQUE:
                continue
            vus = set()
            for jeu in inci.jeux_de_noms(composition):
                vus |= jeu
            compteur.update(vus)
        return inci.Lexique(cle for cle, n in compteur.items()
                            if n >= OCCURRENCES_MIN_LEXIQUE)

    def nom(self, id_produit):
        ligne = self.par_id.get(id_produit) or {}
        return ligne.get(COL_NOM) or ligne.get(COL_LIBELLE) or ''

    def proprietaires(self, code, sauf=None):
        """Fiches portant déjà ce code-barres, hors `sauf`."""
        return [(l[COL_ID], self.nom(l[COL_ID]))
                for l in self.par_code.get(cb.chiffres(code), [])
                if l.get(COL_ID) != sauf]

    def compositions_par_marque(self, filtre_source=None):
        """Compte, marque par marque, les compositions déjà obtenues."""
        compte = Counter()
        for ligne in self.lignes:
            if not isinstance(ligne.get(COL_INCI), str) or not ligne[COL_INCI].strip():
                continue
            if filtre_source and filtre_source.lower() not in str(
                    ligne.get(COL_SOURCE_INCI, '')).lower():
                continue
            marque = str(ligne.get(COL_MARQUE) or '').strip().lower()
            if marque:
                compte[marque] += 1
        return compte


def remplis(chemin_source, chemin_sortie, ecritures):
    """Copie un classeur et n'écrit que les cellules demandées.

    `ecritures` : {nom de feuille: {(ligne, colonne): valeur}}, la ligne 1 étant
    l'en-tête. Une cellule déjà remplie n'est jamais écrasée.
    """
    os.makedirs(os.path.dirname(chemin_sortie) or '.', exist_ok=True)
    shutil.copy(chemin_source, chemin_sortie)
    os.chmod(chemin_sortie, 0o644)
    classeur = openpyxl.load_workbook(chemin_sortie)
    ecrites = ignorees = 0
    for feuille, cellules in ecritures.items():
        onglet = classeur[feuille]
        for (ligne, colonne), valeur in cellules.items():
            if valeur is None or valeur == '':
                continue
            cellule = onglet.cell(row=ligne, column=colonne)
            if cellule.value not in (None, ''):
                ignorees += 1
                continue
            cellule.value = valeur
            ecrites += 1
    classeur.save(chemin_sortie)
    return ecrites, ignorees


def verifie_integrite(chemin_source, chemin_sortie, colonnes_autorisees):
    """Relit les deux classeurs et vérifie qu'aucune autre cellule n'a bougé.

    À lancer avant tout renvoi à Momo : c'est ce contrôle qui garantit que la
    réintégration dans le catalogue fonctionnera.
    """
    avant = openpyxl.load_workbook(chemin_source, data_only=True)
    apres = openpyxl.load_workbook(chemin_sortie, data_only=True)
    if avant.sheetnames != apres.sheetnames:
        return False, [f'feuilles différentes : {avant.sheetnames} / {apres.sheetnames}']

    ecarts = []
    for nom in avant.sheetnames:
        a, b = avant[nom], apres[nom]
        if (a.max_row, a.max_column) != (b.max_row, b.max_column):
            ecarts.append(f'{nom} : dimensions modifiées')
            continue
        permises = set(colonnes_autorisees.get(nom, {}).values())
        for ligne in range(1, a.max_row + 1):
            for colonne in range(1, a.max_column + 1):
                va, vb = a.cell(ligne, colonne).value, b.cell(ligne, colonne).value
                if va == vb:
                    continue
                if colonne in permises and va in (None, ''):
                    continue
                ecarts.append(f'{nom} ligne {ligne} colonne {colonne} : '
                              f'{va!r} devenu {vb!r}')
    return not ecarts, ecarts
