#!/usr/bin/env python3
"""
Agent Catalogue — Normalisation et comparaison des listes INCI

Deux listes INCI relevées sur deux sites décrivent souvent le même produit tout
en étant littéralement différentes : traduction française, encodage cassé,
séparateurs perdus, légendes de bas d'étiquette, fautes de frappe. Ce module
ramène une liste à une forme comparable, puis mesure si deux listes décrivent la
même formule.

Il ne décide rien : les règles de décision sont dans verification.py.
"""
import re
import unicodedata

# ── Encodage ──────────────────────────────────────────────────────────────────

MOJIBAKE = re.compile(r'Ã[\x80-\xbf©¨ªº«»]|â€|Â[\xa0-\xbf]|ï¿½')
MAX_PASSES_MOJIBAKE = 2


def a_du_mojibake(texte):
    return bool(MOJIBAKE.search(texte or ''))


def corrige_mojibake(texte):
    """« MinÃ©rale » → « Minérale » (UTF-8 relu en cp1252)."""
    if not texte:
        return texte
    sortie = texte
    for _ in range(MAX_PASSES_MOJIBAKE):
        if not a_du_mojibake(sortie):
            break
        try:
            sortie = sortie.encode('cp1252').decode('utf-8')
        except (UnicodeEncodeError, UnicodeDecodeError):
            break
    return sortie


def sans_accents(texte):
    decompose = unicodedata.normalize('NFD', str(texte or ''))
    return ''.join(c for c in decompose if unicodedata.category(c) != 'Mn')


# ── Bruit d'étiquetage ────────────────────────────────────────────────────────

EN_TETE = re.compile(
    r'^\s*(liste\s+des\s+ingr[ée]dients?|ingr[ée]dients?|composition|inci|'
    r'ingredients\s*list|formule)\s*[:：\-]\s*', re.I)

# Mentions qui ne font pas partie de la liste réglementaire
LEGENDES = [
    r"ingr[ée]dients?\s*issus?\s+de\s+l.agriculture\s+biologique.*",
    r"\*?\s*issus?\s+de\s+l.agriculture\s+biologique.*",
    r"ingr[ée]dient\s+d.origine\s+naturelle.*",
    r"constituants?\s+naturels?\s+du\s+concentr[ée]\s+aromatique.*",
    r"organic\s+cultivation.*",
    r"conditionnement.*", r"\bformat\b\s*:.*",
    r"[ée]viter\s+le\s+contour\s+des\s+yeux.*",
    r"sans\s+(silicone|paraben|huiles?\s+min[ée]rales?)[^,;]*",
    r"liste\s+indicative.*", r"[àa]\s+v[ée]rifier\s+sur\s+l.emballage.*",
    r"composition\s+non\s+contractuelle.*", r"\bsource\s*:.*",
    r"pour\s+(apaiser|hydrater|prot[ée]ger)\s*:?",
    r"\betc\.?\b.*",
    r"\[\s*bi\s*\d+\s*\]", r"\(\s*bi\s*\d+\s*\)",
]
LEGENDES_RE = re.compile('|'.join('(?:%s)' % p for p in LEGENDES), re.I)

# Une « version » portant ces mentions n'est pas une liste INCI exploitable
PAS_UNE_LISTE = re.compile(
    r"liste\s+indicative|sources?\s+disponibles?|[àa]\s+v[ée]rifier\s+sur\s+l.emballage|"
    r"non\s+communiqu[ée]|non\s+renseign[ée]|voir\s+l.emballage|\betc\.\s*\)|"
    r"composition\s+non\s+contractuelle", re.I)

# Les virgules d'un préfixe de position chimique appartiennent au nom :
# « 1,2-HEXANEDIOL », « 1,2,6-HEXANETRIOL ». Pas « 441,000 ppm » ni « CI 77,891 ».
SEPARATEUR = re.compile(r'(?:[;•·\u2022]|,(?!(?<=\d,)\d(?:,\d)*-))+')

# Renvois de bas d'étiquette collés à l'ingrédient : « Glycerin* », « Aqua (4) »
RENVOI = re.compile(
    r'(?:[\*\u00b0\u2020\u2021\u00b9\u00b2\u00b3~^]+'
    r'|\((?:\d{1,2})\)|\[(?:\d{1,2})\]'
    r'|(?<=[a-z])\s+\d{1,2})\s*$', re.I)


def _sans_renvoi(fragment):
    precedent = None
    while precedent != fragment:
        precedent = fragment
        fragment = RENVOI.sub('', fragment).strip(' .\t\r\n')
    return fragment


def nettoie(texte):
    """Prépare un texte pour la COMPARAISON (pas pour l'écriture)."""
    if not isinstance(texte, str):
        return ''
    t = corrige_mojibake(texte).replace('\u00a0', ' ')
    t = re.sub(r'\s+', ' ', t).strip()
    t = EN_TETE.sub('', t)
    t = LEGENDES_RE.sub(' ', t)
    return re.sub(r'\s+', ' ', t).strip(' .;,')


def ingredients(texte):
    """Découpe une liste INCI en ingrédients."""
    t = nettoie(texte)
    if not t:
        return []
    sortie = []
    for part in SEPARATEUR.split(t):
        part = _sans_renvoi(EN_TETE.sub('', part).strip(' .\t\r\n*'))
        if part:
            sortie.append(part)
    return sortie


# ── Clés de comparaison ───────────────────────────────────────────────────────

PARENTHESE = re.compile(r'\(([^)]*)\)')
MOTS_PAR_SEGMENT_MAX = 3

# Mêmes ingrédients, écritures différentes
SYNONYMES = {
    'water': 'aqua', 'eau': 'aqua', 'aquawater': 'aqua', 'wateraqua': 'aqua',
    'aquawatereau': 'aqua', 'wateraquaeau': 'aqua', 'aquaeau': 'aqua', 'watereau': 'aqua',
    'glycerine': 'glycerin', 'glycerol': 'glycerin',
    'mineraloil': 'paraffinumliquidum', 'huileminerale': 'paraffinumliquidum',
    'fragrance': 'parfum', 'perfume': 'parfum', 'parfumfragrance': 'parfum',
    'fragranceparfum': 'parfum', 'aroma': 'parfum', 'fragance': 'parfum',
    'titaniumdioxide': 'ci77891', 'dioxydedetitane': 'ci77891',
    'ironoxides': 'ci77491', 'oxydesdefer': 'ci77491',
    'sheabutter': 'butyrospermumparkiibutter',
    'beurredekarite': 'butyrospermumparkiibutter',
    'edta': 'disodiumedta',
    'betain': 'betaine',
    'microcristallinecellulose': 'microcrystallinecellulose',
}


def _cle(fragment):
    return re.sub(r'[^a-z0-9]+', '', sans_accents(fragment).lower())


def noms(ingredient):
    """Toutes les écritures possibles d'un ingrédient.

    « Mineral Oil (Paraffinum Liquidum/Huile minérale) » rend les trois noms,
    pour qu'il s'apparie avec « Paraffinum Liquidum » écrit seul ailleurs.
    """
    brut = corrige_mojibake(ingredient)
    trouves = set()
    dans_parentheses = PARENTHESE.findall(brut)
    hors_parentheses = PARENTHESE.sub(' ', brut)
    for candidat in [hors_parentheses, brut] + dans_parentheses:
        for bloc in re.split(r'[\\|]', candidat.strip()):
            bloc = bloc.strip()
            if not bloc:
                continue
            trouves.add(_cle(bloc))
            segments = [s.strip() for s in bloc.split('/') if s.strip()]
            if len(segments) >= 2 and all(len(s.split()) <= MOTS_PAR_SEGMENT_MAX
                                          for s in segments):
                trouves.update(_cle(s) for s in segments)
    trouves.discard('')
    trouves |= {SYNONYMES[n] for n in list(trouves) if n in SYNONYMES}
    return trouves


def jeux_de_noms(texte):
    return [noms(i) for i in ingredients(texte)]


def cles_principales(texte):
    """Une clé par ingrédient, dans l'ordre : sert à juger de l'ordre officiel."""
    sortie = []
    for ingredient in ingredients(texte):
        possibles = noms(ingredient)
        principale = next((SYNONYMES[n] for n in sorted(possibles, key=len, reverse=True)
                           if n in SYNONYMES), None)
        if principale is None:
            premier = re.split(r'[\\|]', corrige_mojibake(ingredient))[0]
            principale = _cle(PARENTHESE.sub(' ', premier))
        sortie.append(principale or _cle(ingredient))
    return sortie


# ── Appariement de deux listes ────────────────────────────────────────────────

# ── Quasi-homonymes (coquilles de transcription) ──────────────────────────────
# « cetyl esthers » / « cetyl esters », « methocinnamate » / « methoxycinnamate »,
# « limanthes » / « limnanthes », « vanilin » / « vanillin » : une lettre d'écart
# dans un nom long, c'est la même molécule mal recopiée. On en tient compte pour
# décider si DEUX RELEVÉS DÉCRIVENT LA MÊME FORMULE — jamais pour choisir la
# meilleure transcription : la coquille reste comptée comme un défaut par
# `qualite`, c'est elle qui fait perdre la version fautive.
LONGUEUR_MIN_QUASI = 7
LONGUEUR_SUBSTITUTION = 10
LONGUEUR_DEUX_ECARTS = 15
LONGUEUR_INSERTION_TOLEREE = 18


def _distance_bornee(a, b, limite):
    """Distance de Levenshtein, abandonnée dès qu'elle dépasse `limite`."""
    if abs(len(a) - len(b)) > limite:
        return limite + 1
    precedente = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        courante = [i]
        for j, cb in enumerate(b, 1):
            courante.append(min(precedente[j] + 1, courante[j - 1] + 1,
                                precedente[j - 1] + (ca != cb)))
        if min(courante) > limite:
            return limite + 1
        precedente = courante
    return precedente[-1]


def proche(cle_a, cle_b, lexique=None):
    """Les deux clés sont-elles deux orthographes du même ingrédient ?

    Les chiffres doivent coïncider exactement : « Oleth-10 » et « Oleth-20 »,
    « CI 77491 » et « CI 77891 » sont des ingrédients différents, pas des
    coquilles. Et si les deux clés figurent au lexique du catalogue, ce sont
    deux noms INCI attestés, donc deux ingrédients distincts
    (« Retinol » / « Retinal ») : passer le lexique est vivement recommandé.
    """
    if cle_a == cle_b:
        return True
    if min(len(cle_a), len(cle_b)) < LONGUEUR_MIN_QUASI:
        return False
    if re.findall(r'\d+', cle_a) != re.findall(r'\d+', cle_b):
        return False
    if lexique and cle_a in lexique and cle_b in lexique:
        return False
    # Des lettres EN PLUS sur un nom court, c'est presque toujours un préfixe
    # chimique, donc une autre molécule : « Glyceryl Dioleate » n'est une
    # coquille ni de « Glyceryl Oleate » ni de « Glyceryl Linoleate ». Sur un
    # nom court, une lettre d'écart au plus ; au-delà de 18 caractères, deux.
    # Sur un nom court, une lettre REMPLACÉE change souvent de molécule
    # (« Retinol » / « Retinal ») alors qu'une lettre en trop ou en moins est
    # une faute de frappe (« vanilin » / « vanillin »).
    ecart = abs(len(cle_a) - len(cle_b))
    if not ecart and min(len(cle_a), len(cle_b)) < LONGUEUR_SUBSTITUTION:
        return False
    if ecart and min(len(cle_a), len(cle_b)) < LONGUEUR_INSERTION_TOLEREE:
        return ecart == 1 and _distance_bornee(cle_a, cle_b, 1) <= 1
    limite = 2 if max(len(cle_a), len(cle_b)) >= LONGUEUR_DEUX_ECARTS else 1
    return _distance_bornee(cle_a, cle_b, limite) <= limite


class Lexique:
    """Vocabulaire INCI attesté par le catalogue.

    Sert à deux choses : savoir si un nom d'ingrédient existe, et savoir si un
    nom inconnu est la faute de frappe d'un nom connu. La distinction compte :
    « Methypropanediol » est une COQUILLE (le catalogue connaît
    « Methylpropanediol »), alors que « [ES500] » est un code de formule — du
    bruit que le nettoyage retire. Écrire une coquille met un faux nom
    d'ingrédient devant une utilisatrice allergique ; écrire du bruit, non.
    """

    def __init__(self, cles):
        self.cles = set(cles)
        self._index = {}
        for cle in self.cles:
            self._index.setdefault(_signature(cle), set()).add(cle)

    def __contains__(self, cle):
        return cle in self.cles

    def __iter__(self):
        return iter(self.cles)

    def __len__(self):
        return len(self.cles)

    def connait(self, jeu):
        """Un des noms de l'ingrédient figure-t-il au lexique ?"""
        return bool(jeu & self.cles)

    def coquille(self, jeu):
        """Clé du lexique dont l'ingrédient est une orthographe fautive."""
        if self.connait(jeu):
            return None
        for cle in jeu:
            if len(cle) < LONGUEUR_MIN_QUASI:
                continue
            chiffres = re.findall(r'\d+', cle)
            for taille in range(len(cle) - 2, len(cle) + 3):
                for candidat in self._index.get((taille, tuple(chiffres)), ()):
                    if proche(cle, candidat):
                        return candidat
        return None


def _signature(cle):
    return (len(cle), tuple(re.findall(r'\d+', cle)))


def _jeux_proches(jeu_a, jeu_b, lexique):
    if jeu_a & jeu_b:
        return True
    return any(proche(a, b, lexique) for a in jeu_a for b in jeu_b)


def _colles(jeux, position):
    """Clés obtenues en recollant l'ingrédient suivant (séparateur perdu)."""
    if position + 1 >= len(jeux):
        return set()
    return {a + b for a in jeux[position] for b in jeux[position + 1]}


def apparie(jeux_a, jeux_b, lexique=None):
    """Apparie deux listes d'ingrédients.

    Tolère les séparateurs perdus : « Hydrogenated Coconut Oil/Jojoba Esters »
    d'un côté et deux ingrédients distincts de l'autre comptent pour un seul
    appariement, sinon la comparaison des formules serait faussée. Tolère aussi
    les coquilles de transcription (voir `proche`).

    Rend (nombre d'appariements, couples de positions, ingrédients de B couverts).
    """
    pris = [False] * len(jeux_b)
    couples = []
    for i, jeu_a in enumerate(jeux_a):
        direct = next((j for j, jeu_b in enumerate(jeux_b)
                       if not pris[j] and jeu_a & jeu_b), None)
        if direct is None:
            direct = next((j for j, jeu_b in enumerate(jeux_b)
                           if not pris[j] and _jeux_proches(jeu_a, jeu_b, lexique)), None)
        if direct is not None:
            pris[direct] = True
            suivant = direct + 1
            if suivant < len(jeux_b) and not pris[suivant] and (jeu_a & jeux_b[suivant]):
                pris[suivant] = True
            couples.append((i, direct))
            continue

        fusion_b = next((j for j in range(len(jeux_b) - 1)
                         if not pris[j] and not pris[j + 1]
                         and _jeux_proches(jeu_a, _colles(jeux_b, j), lexique)),
                        None)
        if fusion_b is not None:
            pris[fusion_b] = pris[fusion_b + 1] = True
            couples.append((i, fusion_b))
            continue

        colles_a = _colles(jeux_a, i)
        if colles_a:
            fusion_a = next((j for j, jeu_b in enumerate(jeux_b)
                             if not pris[j] and _jeux_proches(colles_a, jeu_b, lexique)),
                            None)
            if fusion_a is not None:
                pris[fusion_a] = True
                couples.append((i, fusion_a))
    return len(couples), couples, sum(pris)


COUPLES_MIN_POUR_ORDRE = 4


def ressemblance(jeux_a, jeux_b, lexique=None):
    """Rend (jaccard, couverture de A, couverture de B, accord d'ordre)."""
    if not jeux_a or not jeux_b:
        return 0.0, 0.0, 0.0, None
    nb, couples, couverts_b = apparie(jeux_a, jeux_b, lexique)
    taille_a, taille_b = len(jeux_a), len(jeux_b)
    union = taille_a + taille_b - couverts_b
    jaccard = nb / union if union > 0 else 0.0

    ordre = None
    if len(couples) >= COUPLES_MIN_POUR_ORDRE:
        positions = [j for _, j in couples]
        concordants = discordants = 0
        for i in range(len(positions)):
            for k in range(i + 1, len(positions)):
                if positions[k] > positions[i]:
                    concordants += 1
                elif positions[k] < positions[i]:
                    discordants += 1
        total = concordants + discordants
        ordre = concordants / total if total else None
    return jaccard, nb / taille_a, couverts_b / taille_b, ordre


# ── Détection du français ─────────────────────────────────────────────────────

LEXIQUE_FR = {
    'eau', 'acide', 'acides', 'huile', 'huiles', 'extrait', 'extraits', 'fleur',
    'fleurs', 'feuille', 'feuilles', 'racine', 'racines', 'beurre', 'cire',
    'alcool', 'glycerine', 'minerale', 'minerales', 'karite', 'graine', 'graines',
    'noyau', 'amande', 'colorant', 'conservateur', 'hydroxyde', 'chlorure',
    'dioxyde', 'oxyde', 'jus', 'poudre', 'sel', 'sels', 'parfum', 'vaseline',
    'cetylique', 'cetearylique', 'stearique', 'benzoique', 'sorbique', 'citrique',
    'lactique', 'salicylique', 'hyaluronique', 'copolymere', 'polymere', 'derive',
    'hydrogene', 'hydrogenee', 'sodique', 'potassique', 'amidon', 'gomme',
    'abeille', 'tournesol', 'olive', 'ricin', 'jojoba', 'avocat', 'coco', 'soja',
    'ble', 'avoine', 'riz', 'miel', 'lait', 'sucre', 'argile', 'talc', 'titane',
    'fer', 'zinc', 'levure', 'algue', 'essentielle', 'essentielles', 'issu',
    'issus', 'biologique', 'naturelle', 'naturel', 'denature', 'denaturee',
}
LEXIQUE_FR = {sans_accents(m).lower() for m in LEXIQUE_FR}

# Mots présents tels quels dans la nomenclature INCI : ils ne prouvent rien
NEUTRES = {'eau', 'parfum', 'aqua', 'mica', 'talc', 'silica', 'alcohol', 'acid',
           'oil', 'extract', 'zinc', 'fer'}

# La nomenclature INCI est en latin et en anglais : elle ne porte aucun accent.
# Un accent dans un nom d'ingrédient signe donc une traduction.
ACCENTUE = re.compile(r'[àâäçéèêëîïôöùûüÿœæ]', re.I)

# « chlorure DE sodium », « oxydes DE fer », « flocons D'avoine » : la
# construction prépositionnelle n'existe pas dans la nomenclature INCI.
PREPOSITIONS_FR = {'de', 'du', 'des', 'aux'}


def _mot_francais(mot):
    """Le mot appartient-il au lexique français (pluriel toléré) ?"""
    return mot in LEXIQUE_FR or (mot.endswith('s') and mot[:-1] in LEXIQUE_FR)


def ingredient_en_francais(ingredient):
    """Un relevé d'ingrédient est-il rédigé en français ?"""
    brut = corrige_mojibake(ingredient)
    if ACCENTUE.search(brut):
        return True
    mots = re.findall(r"[a-z']+", sans_accents(brut).lower())
    if {m for m in mots if _mot_francais(m)} - NEUTRES:
        return True
    return bool(PREPOSITIONS_FR.intersection(mots)
                or any(m.startswith("d'") and len(m) > 2 for m in mots))


def part_de_francais(texte):
    """Part des ingrédients écrits en français (0 à 1)."""
    liste = ingredients(texte)
    if not liste:
        return 0.0
    return sum(1 for i in liste if ingredient_en_francais(i)) / len(liste)


# ── Qualité d'une transcription ───────────────────────────────────────────────

INGREDIENTS_MIN_POUR_ORDRE_ALPHA = 8
COLLAGE = re.compile(r'[a-z]{2}[A-Z][a-z]{2}')


def part_alphabetique(texte):
    """Part des couples consécutifs rangés par ordre alphabétique.

    Proche de 1 : la liste a été triée, ce n'est donc plus l'ordre officiel et
    l'information de concentration est perdue.
    """
    cles = [c for c in cles_principales(texte) if c]
    if len(cles) < INGREDIENTS_MIN_POUR_ORDRE_ALPHA:
        return 0.0
    ranges = sum(1 for a, b in zip(cles, cles[1:]) if a <= b)
    return ranges / (len(cles) - 1)


def qualite(texte, lexique=None, autres_versions=()):
    """Défauts d'une transcription. Plus les compteurs sont bas, mieux c'est.

    `lexique` : ensemble de clés INCI connues (voir lexique.py).
    `autres_versions` : les autres relevés du même produit, pour repérer les
    fautes de frappe — un ingrédient absent de toutes les autres versions est
    presque toujours une coquille.
    """
    brut = texte or ''
    liste = ingredients(texte)
    jeux = jeux_de_noms(texte)

    orphelins = 0
    if autres_versions:
        jeux_autres = [jeux_de_noms(v) for v in autres_versions]
        for jeu in jeux:
            if not any(jeu & autre for version in jeux_autres for autre in version):
                orphelins += 1

    reconnus, coquilles = 0.0, 0
    if lexique is not None and not isinstance(lexique, Lexique):
        lexique = Lexique(lexique)
    if lexique and jeux:
        reconnus = sum(1 for jeu in jeux if lexique.connait(jeu)) / len(jeux)
        coquilles = sum(1 for jeu in jeux if lexique.coquille(jeu))

    return {
        'nb': len(liste),
        'mojibake': int(a_du_mojibake(brut)),
        'francais': part_de_francais(texte),
        'alphabetique': part_alphabetique(texte),
        'colles': sum(1 for i in liste if COLLAGE.search(corrige_mojibake(i))),
        'minuscules': int(brut.strip() == brut.strip().lower()),
        'pas_une_liste': int(bool(PAS_UNE_LISTE.search(brut))),
        'en_tete': int(bool(EN_TETE.search(brut.strip()))
                       or bool(re.search(r'ingr[ée]dients?\s*:', brut, re.I))),
        'legendes': len(LEGENDES_RE.findall(brut)),
        'doublons': len(liste) - len(set(cles_principales(texte))),
        'orphelins': orphelins,
        'reconnus': reconnus,
        'coquilles': coquilles,
    }


# ── Nettoyage avant écriture ──────────────────────────────────────────────────

# Volontairement plus prudent que `nettoie` : on écrit dans le catalogue, donc on
# ne retire que ce qui n'est sûrement pas un ingrédient. La liste
# « peut contenir / may contain » est CONSERVÉE : elle fait partie de l'INCI.
LEGENDES_SORTIE = [
    r"\*+\s*ingr[ée]dients?\s+issus?\s+de\s+l.agriculture\s+biologique.*$",
    r"\*+\s*issus?\s+de\s+l.agriculture\s+biologique.*$",
    r"\*+\s*ingr[ée]dient\s+d.origine\s+naturelle.*$",
    r"\*+\s*organic\s+cultivation.*$",
    r"\*+\s*constituants?\s+naturels?\s+du\s+concentr[ée]\s+aromatique.*$",
    r"issu\s+de\s+l.agriculture\s+biologique\s+contr[ôo]l[ée]e.*$",
    r"\[\s*bi\s*\d+\s*\]\.?\s*$",
    r"\(\s*fcv\s*\d+\s*\)\s*$",
    r"[,;]\s*sans\s+(silicone|paraben|huiles?\s+min[ée]rales?)[^,;]*",
    r"conditionnement[^,;]*$",
    r"composition\s+non\s+contractuelle.*$",
]
LEGENDES_SORTIE_RE = re.compile('|'.join('(?:%s)' % p for p in LEGENDES_SORTIE), re.I)


def pour_ecriture(texte):
    """Corrige l'encodage, retire l'en-tête, les codes de formule et les légendes."""
    if not isinstance(texte, str):
        return texte
    t = corrige_mojibake(texte).replace('\u00a0', ' ')
    t = re.sub(r'\s+', ' ', t).strip()
    t = EN_TETE.sub('', t)
    precedent = None
    while precedent != t:
        precedent = t
        t = LEGENDES_SORTIE_RE.sub('', t).strip(' .,;*')
    t = re.sub(r'\s+([,;])', r'\1', t)
    t = re.sub(r'\s+', ' ', t).strip(' ,;')
    return (t + '.') if t and not t.endswith('.') else t
