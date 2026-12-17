#!/usr/bin/env python3
"""
Agent Catalogue — Contrôles sur les codes-barres

Ce qui peut être vérifié sans avoir l'emballage en main :
  - la clé de contrôle EAN-8 / EAN-13 / UPC-A / GTIN-14 ;
  - le préfixe GS1, qui donne le pays d'enregistrement ;
  - les préfixes 2xx, réservés à l'usage interne des magasins ;
  - la cohérence du préfixe fabricant avec ceux déjà utilisés par la marque ;
  - l'unicité : un code ne peut pas désigner deux produits différents.

Aucun de ces contrôles ne remplace la lecture de l'emballage (consigne n°4) :
ils écartent des codes faux, ils ne prouvent pas qu'un code est le bon.
"""
import re
from collections import Counter

LONGUEURS_VALIDES = (8, 12, 13, 14)
PREFIXE_FABRICANT_DEFAUT = 7


def chiffres(valeur):
    return re.sub(r'\D', '', str(valeur or ''))


def codes(cellule):
    """Une cellule peut contenir plusieurs candidats séparés par ; , / ou espace."""
    morceaux = re.split(r'[;,/\s]+', str(cellule or ''))
    return [c for c in (chiffres(m) for m in morceaux) if c]


def en_ean13(code):
    """Ramène un UPC-A à 12 chiffres en EAN-13 (ajout du zéro de tête)."""
    d = chiffres(code)
    return '0' + d if len(d) == 12 else d


def cle_valide(code):
    """Vérifie le chiffre-clé (modulo 10 pondéré GS1)."""
    d = en_ean13(code)
    if len(d) not in LONGUEURS_VALIDES:
        return False
    corps, attendu = d[:-1], int(d[-1])
    if len(d) == 8:
        poids = [3, 1] * 4
    elif len(d) == 13:
        poids = [1, 3] * 6
    else:
        poids = ([3, 1] * 7)[:len(corps)]
    total = sum(int(c) * p for c, p in zip(corps, poids))
    return (10 - total % 10) % 10 == attendu


def prefixe(code, longueur=PREFIXE_FABRICANT_DEFAUT):
    return en_ean13(code)[:longueur]


def est_code_magasin(code):
    """Préfixe 2xx : code attribué en magasin, jamais par le fabricant."""
    return en_ean13(code).startswith('2')


PAYS_GS1 = [
    ((0, 19), 'États-Unis / Canada'), ((30, 39), 'États-Unis'), ((50, 59), 'coupons'),
    ((60, 139), 'États-Unis / Canada'), ((200, 299), 'usage interne magasin'),
    ((300, 379), 'France'), ((380, 380), 'Bulgarie'), ((400, 440), 'Allemagne'),
    ((450, 459), 'Japon'), ((460, 469), 'Russie'), ((470, 479), 'divers'),
    ((480, 489), 'Philippines / divers'), ((490, 499), 'Japon'),
    ((500, 509), 'Royaume-Uni'), ((520, 521), 'Grèce'), ((528, 528), 'Liban'),
    ((539, 539), 'Irlande'), ((540, 549), 'Belgique / Luxembourg'),
    ((560, 560), 'Portugal'), ((569, 569), 'Islande'), ((570, 579), 'Danemark'),
    ((590, 590), 'Pologne'), ((594, 594), 'Roumanie'), ((599, 599), 'Hongrie'),
    ((600, 601), 'Afrique du Sud'), ((640, 649), 'Finlande'), ((690, 699), 'Chine'),
    ((700, 709), 'Norvège'), ((729, 729), 'Israël'), ((730, 739), 'Suède'),
    ((740, 745), 'Amérique centrale'), ((750, 750), 'Mexique'),
    ((759, 759), 'Venezuela'), ((760, 769), 'Suisse'), ((770, 771), 'Colombie'),
    ((773, 773), 'Uruguay'), ((775, 775), 'Pérou'), ((779, 779), 'Argentine'),
    ((780, 780), 'Chili'), ((784, 784), 'Paraguay'), ((786, 786), 'Équateur'),
    ((789, 790), 'Brésil'), ((800, 839), 'Italie'), ((840, 849), 'Espagne'),
    ((850, 850), 'Cuba'), ((858, 858), 'Slovaquie'), ((859, 859), 'Tchéquie'),
    ((860, 860), 'Serbie'), ((865, 865), 'Mongolie'), ((867, 867), 'Corée du Nord'),
    ((868, 869), 'Turquie'), ((870, 879), 'Pays-Bas'), ((880, 880), 'Corée du Sud'),
    ((884, 884), 'Cambodge'), ((885, 885), 'Thaïlande'), ((888, 888), 'Singapour'),
    ((890, 890), 'Inde'), ((893, 893), 'Viêt Nam'), ((896, 896), 'Pakistan'),
    ((899, 899), 'Indonésie'), ((900, 919), 'Autriche'), ((930, 939), 'Australie'),
    ((940, 949), 'Nouvelle-Zélande'), ((955, 955), 'Malaisie'), ((958, 958), 'Macao'),
    ((977, 977), 'publications'), ((978, 979), 'livres'), ((980, 980), 'reçus'),
    ((981, 984), 'coupons'), ((990, 999), 'coupons'),
]


def pays(code):
    d = en_ean13(code)
    if len(d) < 3:
        return None
    tete = int(d[:3])
    return next((nom for (bas, haut), nom in PAYS_GS1 if bas <= tete <= haut), None)


def prefixes_par_marque(lignes, longueur=PREFIXE_FABRICANT_DEFAUT):
    """Compte les préfixes fabricant déjà utilisés, marque par marque.

    `lignes` : itérable de (marque, code-barres).
    """
    index = {}
    for marque, code in lignes:
        d = chiffres(code)
        if not d or not isinstance(marque, str):
            continue
        index.setdefault(marque.strip().lower(), Counter())[prefixe(d, longueur)] += 1
    return index


def controle(code, marque=None, prefixes=None, proprietaires=()):
    """Passe un code au crible. Rend (liste des contrôles OK, liste des blocages).

    `proprietaires` : fiches du catalogue portant déjà ce code, sous forme de
    (id_produit, nom) — à qualifier ensuite : même produit (corroboration) ou
    produit différent (contradiction).
    """
    verifs, blocages = [], []
    if not code:
        return verifs, ['aucun code proposé']

    if cle_valide(code):
        verifs.append('clé de contrôle EAN valide')
    else:
        blocages.append('clé de contrôle EAN invalide')

    if est_code_magasin(code):
        blocages.append('préfixe GS1 2xx : code interne de magasin, pas un code fabricant')

    origine = pays(code)
    if origine:
        verifs.append(f'préfixe GS1 : {origine}')

    if marque and prefixes:
        connus = prefixes.get(marque.strip().lower())
        if connus:
            tete = prefixe(code)
            if tete in connus:
                verifs.append(f'préfixe fabricant {tete} déjà utilisé par {marque} '
                              f'({connus[tete]} fiches)')
            else:
                habituels = ', '.join(p for p, _ in connus.most_common(3))
                blocages.append(f'préfixe {tete} jamais vu chez {marque} '
                                f'(habituels : {habituels})')

    if proprietaires:
        detail = '; '.join(f'{pid} ({str(nom)[:40]})' for pid, nom in proprietaires[:2])
        blocages.append(f'code déjà porté au catalogue par {detail}')
    else:
        verifs.append('code non attribué à une autre fiche du catalogue')

    return verifs, blocages
