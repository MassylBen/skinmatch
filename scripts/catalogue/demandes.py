#!/usr/bin/env python3
"""
Agent Catalogue — dossiers de demande aux marques

Le robot ne retrouvera pas tout. Mesuré sur quatre sites de marque (décembre
2026), il couvre 300 à 900 des 10 052 compositions manquantes au mieux : les
sites ne montrent que la gamme actuelle. Le reste se demande. Ce module prépare
ces demandes : un classeur par marque, prêt à être renvoyé rempli, et le texte
du courriel qui l'accompagne.

La même demande sert au tri entre produits encore vendus et produits arrêtés :
la marque est la mieux placée pour le dire, d'où la dernière colonne.

Le classeur produit a EXACTEMENT les colonnes que Momo réintègre (ID produit,
code-barres, libellé, composition, source) : une réponse remplie se recolle
sans retouche. C'est la raison d'être du format, pas une coquetterie.

Priorité de traitement : les marques qui pèsent le plus. 1 172 marques restent ;
les 10 premières font 14 % du reste, les 200 premières 70 %. Commencer par les
grandes marques, c'est obtenir la moitié du catalogue en quelques dizaines de
courriels.
"""
import os
import re
import unicodedata
from collections import defaultdict

import openpyxl

import catalogue

COLONNES_DEMANDE = [
    ('ID produit', 22),
    ('Code-barres', 16),
    ('Libellé', 46),
    ('Contenance / format', 20),
    ('Composition INCI complète, dans l\'ordre officiel', 90),
    ('Source (emballage, fiche technique, site)', 34),
    # Ajoutée en dernière position : les colonnes que Momo réintègre gardent
    # leur place et leur intitulé.
    ('Toujours commercialisé en France ? (oui / non)', 20),
]

# Ce que la marque doit lire avant de remplir : ce sont les consignes de Momo,
# reformulées à son intention. Sans elles, on reçoit des listes traduites,
# triées ou incomplètes — et elles sont inutilisables.
NOTICE = [
    "Merci de compléter la colonne « Composition INCI complète » pour chaque "
    "référence ci-dessous.",
    '',
    "1. La liste doit être celle de l'emballage, ENTIÈRE et dans l'ORDRE "
    "officiel : l'ordre porte l'information de concentration.",
    "2. En nomenclature INCI (latin / anglais), pas en traduction française : "
    "« Aqua », pas « Eau » ; « Butyrospermum Parkii Butter », pas « beurre de "
    "karité ».",
    "3. Une composition ne vaut que pour la formule exacte de la référence : "
    "une version teintée, enfant, ou à SPF différent doit être renseignée sur "
    "sa propre ligne.",
    "4. Pour chaque référence, indiquez dans la dernière colonne si elle est "
    "toujours commercialisée en France (oui / non). Pour une référence arrêtée, "
    "la composition n'est pas nécessaire.",
    "5. En cas de doute sur une référence, laissez la ligne vide : une case "
    "vide se redemande, une composition erronée se retrouve dans une "
    "application utilisée par des personnes allergiques ou enceintes.",
]

COURRIEL = """Objet : {marque} — demande de compositions INCI ({nombre} références)

Bonjour,

Nous référençons les produits de soin vendus en France dans une application
d'aide au choix destinée au grand public. Pour {nombre} de vos références, nous
ne disposons pas de la liste INCI complète, et nous préférons ne rien afficher
plutôt qu'afficher une liste approximative : nos utilisatrices s'en servent
notamment pour éviter un allergène ou un actif déconseillé pendant la grossesse.

Vous trouverez en pièce jointe un tableau listant ces références (identifiant,
code-barres, libellé). Il suffit de compléter la colonne « Composition INCI
complète » et de nous le renvoyer ; le format est prêt pour une réintégration
automatique.

Deux précisions utiles :
— la liste doit être complète et dans l'ordre officiel de l'emballage ;
— en nomenclature INCI, et non en traduction française.

Pour chaque référence, la dernière colonne demande simplement si elle est
toujours commercialisée en France. Pour une référence arrêtée, ce « non » nous
suffit : inutile d'en chercher la composition.

Nous restons à votre disposition pour toute question, et vous remercions par
avance du temps que vous voudrez bien y consacrer.

Cordialement,
{signature}
"""


def nom_de_fichier(marque):
    sans_accent = unicodedata.normalize('NFKD', str(marque or 'marque'))
    sans_accent = sans_accent.encode('ascii', 'ignore').decode('ascii')
    propre = re.sub(r'[^A-Za-z0-9]+', '_', sans_accent).strip('_').lower()
    return propre or 'marque'


def par_marque(lignes, colonne_marque='Marque'):
    groupes = defaultdict(list)
    for ligne in lignes:
        groupes[str(ligne.get(colonne_marque) or '').strip()].append(ligne)
    groupes.pop('', None)
    return groupes


def classement(groupes):
    """Marques triées par nombre de références manquantes, la plus lourde d'abord."""
    return sorted(groupes.items(), key=lambda couple: (-len(couple[1]), couple[0]))


def ecris_dossier(marque, lignes, dossier, cat=None, signature='L\'équipe SkinMatch'):
    """Écrit le classeur et le courriel d'une marque. Rend leurs chemins."""
    os.makedirs(dossier, exist_ok=True)
    base = nom_de_fichier(marque)
    chemin_xlsx = os.path.join(dossier, f'{base}_compositions_a_fournir.xlsx')
    chemin_txt = os.path.join(dossier, f'{base}_courriel.txt')

    classeur = openpyxl.Workbook()
    onglet = classeur.active
    onglet.title = 'À remplir'

    for ligne_notice in NOTICE:
        onglet.append([ligne_notice])
    onglet.append([])
    depart = onglet.max_row + 1

    onglet.append([intitule for intitule, _ in COLONNES_DEMANDE])
    for numero, (_, largeur) in enumerate(COLONNES_DEMANDE, start=1):
        onglet.column_dimensions[openpyxl.utils.get_column_letter(numero)].width = largeur

    for ligne in lignes:
        identifiant = ligne.get('ID produit')
        onglet.append([
            identifiant,
            ligne.get('Code-barres'),
            ligne.get('Libellé') or ligne.get('Nom officiel'),
            (cat.par_id.get(identifiant, {}).get(catalogue.COL_FORMAT) if cat else None),
            None,
            None,
            None,
        ])
    onglet.freeze_panes = onglet.cell(row=depart + 1, column=1)
    classeur.save(chemin_xlsx)

    with open(chemin_txt, 'w', encoding='utf-8') as fichier:
        fichier.write(COURRIEL.format(marque=marque, nombre=len(lignes),
                                      signature=signature))
    return chemin_xlsx, chemin_txt


def prepare(lignes, dossier, cat=None, nombre_de_marques=None, minimum=1,
            signature="L'équipe SkinMatch"):
    """Prépare les dossiers des marques les plus lourdes. Rend le récapitulatif."""
    groupes = {m: l for m, l in par_marque(lignes).items() if len(l) >= minimum}
    ordre = classement(groupes)
    if nombre_de_marques:
        ordre = ordre[:nombre_de_marques]
    recapitulatif = []
    for marque, lignes_marque in ordre:
        chemin_xlsx, chemin_txt = ecris_dossier(marque, lignes_marque, dossier,
                                                cat, signature)
        recapitulatif.append({'marque': marque, 'references': len(lignes_marque),
                              'classeur': chemin_xlsx, 'courriel': chemin_txt})
    return recapitulatif
