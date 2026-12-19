#!/usr/bin/env python3
"""
Agent Catalogue — lecture des photos d'emballage

L'emballage fait foi (hiérarchie des sources) : c'est la formule réellement
vendue. Ce module lit des photos du dos des boîtes, en sort la liste INCI et
l'évalue avec les mêmes contrôles que les pages web. Il n'écrit rien au
catalogue et ne corrige rien de lui-même : une lecture automatique fait des
fautes (« GLYCERlN », « CETEARYL ALCOH0L »), et une faute écrite est un faux
nom d'ingrédient devant une personne allergique. Pour chaque mot non reconnu,
il propose le nom INCI attesté le plus proche ; la personne qui relit décide.

Identification du produit, dans cet ordre :
1. le nom du fichier : le code-barres (« 3264680005930.jpg ») ou l'ID produit
   (« PHA-3264680005930.jpg ») ; plusieurs photos d'un même produit :
   « 3264680005930_2.jpg » ;
2. le code-barres lu sur la photo (outil `zbarimg`, s'il est installé).

Outils externes : `tesseract` (lecture du texte, langues eng et fra) et,
facultatif, `zbarimg` (codes-barres). Linux : apt install tesseract-ocr
tesseract-ocr-fra zbar-tools ; macOS : brew install tesseract tesseract-lang zbar.
"""
import os
import re
import shutil
import subprocess
import tempfile

import codes_barres as cb
import collecte
import inci

EXTENSIONS = ('.jpg', '.jpeg', '.png', '.webp', '.tif', '.tiff', '.bmp')
LARGEUR_MIN_LECTURE = 2000          # en dessous, on agrandit : le texte INCI est minuscule
DELAI_MAX_LECTURE = 120             # secondes par photo
LANGUES = 'eng+fra'
MODE_PAGE = '4'                     # une colonne de texte, tailles variables
LONGUEUR_MIN_LISTE = 40
ID_PRODUIT = re.compile(r'^((?:PHA|PRD)-[0-9A-Z]+)', re.I)
CODE_DANS_LE_NOM = re.compile(r'^(\d{8}|\d{12,14})(?:\D|$)')

# Ce qui suit la liste sur un emballage, et l'arrête.
FIN_DE_LISTE = re.compile(
    r'^\s*(?:fabriqu|made\s+in|lot\b|pao\b|exp\b|conserver|pr[ée]cautions?|mode\s+d|'
    r'utilisation|distribu|www\.|e?\s*\d+\s*(?:ml|g)\b|attention|warning|directions)',
    re.I)


class OutilManquant(RuntimeError):
    pass


def outils():
    """Rend (tesseract disponible, zbarimg disponible)."""
    return bool(shutil.which('tesseract')), bool(shutil.which('zbarimg'))


def photos_du_dossier(dossier):
    return sorted(os.path.join(dossier, f) for f in os.listdir(dossier)
                  if f.lower().endswith(EXTENSIONS))


def _prepare_image(chemin, dossier_temporaire):
    """Niveaux de gris, contraste étiré, agrandie si trop petite."""
    from PIL import Image, ImageOps
    image = Image.open(chemin)
    image = ImageOps.exif_transpose(image).convert('L')
    if image.width < LARGEUR_MIN_LECTURE:
        facteur = LARGEUR_MIN_LECTURE / image.width
        image = image.resize((LARGEUR_MIN_LECTURE, int(image.height * facteur)),
                             Image.LANCZOS)
    image = ImageOps.autocontrast(image)
    sortie = os.path.join(dossier_temporaire, 'lecture.png')
    image.save(sortie)
    return sortie


def texte_de_photo(chemin):
    if not shutil.which('tesseract'):
        raise OutilManquant('tesseract introuvable : voir l\'en-tête de photos.py')
    with tempfile.TemporaryDirectory() as dossier:
        image = _prepare_image(chemin, dossier)
        resultat = subprocess.run(
            ['tesseract', image, 'stdout', '-l', LANGUES, '--psm', MODE_PAGE],
            capture_output=True, text=True, timeout=DELAI_MAX_LECTURE, check=False)
    return resultat.stdout


def codes_lus(chemin):
    """Codes-barres EAN valides lus sur la photo (vide sans zbarimg)."""
    if not shutil.which('zbarimg'):
        return []
    resultat = subprocess.run(['zbarimg', '--quiet', '--raw', chemin],
                              capture_output=True, text=True,
                              timeout=DELAI_MAX_LECTURE, check=False)
    trouves = []
    for ligne in resultat.stdout.splitlines():
        code = cb.chiffres(ligne)
        if code and cb.cle_valide(code) and code not in trouves:
            trouves.append(code)
    return trouves


def identifie(chemin, fiches_par_id, fiches_par_code, codes=()):
    """Rend (fiche ou None, comment elle a été identifiée)."""
    nom = os.path.splitext(os.path.basename(chemin))[0]
    identifiant = ID_PRODUIT.match(nom)
    if identifiant:
        cle = identifiant.group(1).upper()
        if cle in fiches_par_id:
            return fiches_par_id[cle], f'nom du fichier (ID {cle})'
    code = CODE_DANS_LE_NOM.match(nom)
    if code:
        for variante in (code.group(1), cb.en_ean13(code.group(1))):
            if variante in fiches_par_code:
                return fiches_par_code[variante], f'nom du fichier (code {variante})'
    for lu in codes:
        for variante in (lu, cb.en_ean13(lu)):
            if variante in fiches_par_code:
                return fiches_par_code[variante], f'code-barres lu sur la photo ({lu})'
    return None, 'non identifiée : nommer la photo d\'après le code-barres'


def liste_inci(texte):
    """La liste INCI d'un texte d'emballage lu automatiquement, ou ''.

    Elle commence après l'intitulé (« Ingredients: », « Composition : ») et
    s'arrête à la mention qui suit d'ordinaire (lot, « fabriqué en »,
    précautions…). Piège réel de la lecture automatique : elle insère des
    lignes vides AU MILIEU de la liste ; s'y arrêter tronquait la liste à cinq
    ingrédients sur vingt-sept, et la liste tronquée passait pour recevable.
    Une ligne vide ne termine donc la liste que si celle-ci s'achève déjà sur
    un point. Un trait d'union en fin de ligne devant une lettre est une
    césure, on recolle le mot.
    """
    lignes = texte.splitlines()
    for numero, ligne in enumerate(lignes):
        intitule = collecte.INTITULES.search(ligne)
        if not intitule:
            continue
        morceaux = [ligne[intitule.end():]]
        apres_un_blanc = False
        for suivante in lignes[numero + 1:]:
            if not suivante.strip():
                apres_un_blanc = True
                continue
            if FIN_DE_LISTE.match(suivante):
                break
            if apres_un_blanc and morceaux[-1].rstrip().endswith('.'):
                break
            morceaux.append(suivante)
            apres_un_blanc = False
        liste = ''
        for morceau in morceaux:
            morceau = morceau.strip()
            if liste.endswith('-') and morceau[:1].isalpha():
                liste = liste[:-1] + morceau
            else:
                liste = f'{liste} {morceau}'.strip()
        liste = liste.strip(' :-–—')
        if len(liste) >= LONGUEUR_MIN_LISTE:
            return liste
    return ''


def ecritures_attestees(lignes_catalogue, colonne_inci):
    """Clé INCI → l'écriture la plus fréquente au catalogue, pour les suggestions."""
    from collections import Counter, defaultdict
    vues = defaultdict(Counter)
    for ligne in lignes_catalogue:
        composition = ligne.get(colonne_inci)
        if not isinstance(composition, str):
            continue
        for ingredient in inci.ingredients(composition):
            for cle in inci.noms(ingredient):
                vues[cle][ingredient.strip()] += 1
    return {cle: compteur.most_common(1)[0][0] for cle, compteur in vues.items()}


def suggestions(texte, lexique, ecritures=None):
    """« mot lu → nom attesté proche » pour chaque ingrédient non reconnu."""
    if not lexique:
        return []
    sortie = []
    for ingredient in inci.ingredients(texte):
        jeu = inci.noms(ingredient)
        if lexique.connait(jeu):
            continue
        proche = lexique.coquille(jeu)
        if proche:
            sortie.append(f'{ingredient} → {(ecritures or {}).get(proche, proche)} ?')
        else:
            sortie.append(f'{ingredient} → inconnu')
    return sortie


def lis_photo(chemin, fiches_par_id, fiches_par_code, lexique=None, ecritures=None):
    """Tout ce qu'une photo donne. N'écrit rien."""
    codes = codes_lus(chemin)
    fiche, identification = identifie(chemin, fiches_par_id, fiches_par_code, codes)
    texte = texte_de_photo(chemin)
    liste = inci.pour_ecriture(liste_inci(texte)) if texte else ''
    if liste:
        recevable, refus, mesures = collecte.evalue(liste, lexique)
    else:
        recevable, refus, mesures = False, ['aucune liste INCI repérée sur la photo'], {}
    return {
        'photo': os.path.basename(chemin),
        'id': fiche.get('ID produit') if fiche else None,
        'code_barres': fiche.get('Code-barres') if fiche else (codes[0] if codes else None),
        'libelle': fiche.get('Libellé') if fiche else None,
        'identification': identification,
        'composition': liste,
        'recevable': recevable,
        'refus': refus,
        'mesures': {c: mesures.get(c) for c in ('nb', 'reconnus', 'coquilles')},
        'suggestions': suggestions(liste, lexique, ecritures) if liste else [],
        'texte_brut': texte,
        'source': 'emballage',
    }
