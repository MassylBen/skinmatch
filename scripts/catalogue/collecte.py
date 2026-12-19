#!/usr/bin/env python3
"""
Agent Catalogue — collecte des compositions sur les sites de marque

Pourquoi les sites de marque, et pas les parapharmacies : sur les 10 052
compositions qui manquent, 8 380 (83 %) appartiennent à 1 142 marques dont le
catalogue ne contient AUCUNE composition venue du site de la marque. La chaîne
de Momo rapproche les produits par code-barres, or les sites de marque ne
publient pas d'EAN : ces 8 380 fiches n'ont donc jamais été regardées là où
l'information est à la fois publique, officielle et complète. Sur les 28 marques
dont le site a été exploité, le taux de réussite est de 32 % (1 547 / 4 763).

Ce que ce module fait :
  1. il demande une page, en respectant robots.txt et un délai entre requêtes ;
  2. il en extrait la liste INCI ;
  3. il la note, et il écrit un CANDIDAT dans un journal.

Ce qu'il ne fait pas, jamais : écrire une composition dans le catalogue. Un
candidat n'entre au catalogue que par `verification.arbitre` ou parce qu'il
vient du site de la marque elle-même — consigne n°4, « une source officielle ».
Le robot propose, les règles disposent.

Rappel de la consigne n°1 : une erreur de composition arrive devant une
utilisatrice allergique ou enceinte. Un candidat douteux se jette ; il ne se
« complète » pas au jugé.
"""
import gzip
from collections import defaultdict
import hashlib
import html
import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
import urllib.robotparser

import inci

# ── Politesse ─────────────────────────────────────────────────────────────────
# Un site de marque n'est pas une API. On se présente, on espace les requêtes,
# on lit robots.txt et on s'arrête à la première interdiction.

AGENT = 'SkinMatchCatalogueBot/1.0 (+contact dans le fichier de configuration)'
DELAI_ENTRE_REQUETES = 2.0      # secondes, par hôte
DELAI_APRES_ERREUR = 10.0
TENTATIVES_MAX = 2
DELAI_LECTURE = 20              # secondes
TAILLE_MAX = 10 * 1024 * 1024   # une fiche produit ou un sitemap de marque

# Codes qui disent « n'insiste pas » : on arrête l'hôte pour la session.
CODES_REFUS = (401, 403, 429, 451)

PROFONDEUR_MAX_SITEMAP = 3
LOC = re.compile(r'<loc>\s*(.*?)\s*</loc>', re.I | re.S)
SITEMAP_INDEX = re.compile(r'<sitemapindex\b', re.I)
SITEMAP_PRODUITS = re.compile(r'produ', re.I)


class Journal:
    """Trace de tout ce que le robot a fait, pour pouvoir le relire."""

    def __init__(self, chemin=None):
        self.chemin = chemin
        self.lignes = []

    def ecris(self, genre, **champs):
        entree = dict(genre=genre, instant=time.strftime('%Y-%m-%dT%H:%M:%S'), **champs)
        self.lignes.append(entree)
        if self.chemin:
            os.makedirs(os.path.dirname(self.chemin) or '.', exist_ok=True)
            with open(self.chemin, 'a', encoding='utf-8') as fichier:
                fichier.write(json.dumps(entree, ensure_ascii=False) + '\n')
        return entree


class Collecteur:
    """Récupère des pages, poliment, et garde en cache ce qu'il a déjà lu.

    `ouvre` est injectable pour les tests : il prend une URL et rend
    (code HTTP, texte). En production c'est `urllib`.
    """

    def __init__(self, cache=None, journal=None, ouvre=None,
                 delai=DELAI_ENTRE_REQUETES, agent=AGENT):
        self.cache = cache
        self.journal = journal or Journal()
        self._ouvre = ouvre or self._ouvre_http
        self.delai = delai
        self.agent = agent
        self._dernier_appel = {}
        self._robots = {}
        self._hotes_fermes = set()
        self.taille_max = TAILLE_MAX

    # -- cache ---------------------------------------------------------------

    def _fichier_cache(self, url):
        if not self.cache:
            return None
        nom = hashlib.sha256(url.encode('utf-8')).hexdigest()[:40] + '.html.gz'
        return os.path.join(self.cache, nom)

    def _lis_cache(self, url):
        chemin = self._fichier_cache(url)
        if chemin and os.path.exists(chemin):
            with gzip.open(chemin, 'rt', encoding='utf-8', errors='replace') as f:
                return f.read()
        return None

    def _ecris_cache(self, url, texte):
        chemin = self._fichier_cache(url)
        if not chemin:
            return
        os.makedirs(self.cache, exist_ok=True)
        with gzip.open(chemin, 'wt', encoding='utf-8') as f:
            f.write(texte)

    # -- robots.txt ----------------------------------------------------------

    def autorise(self, url):
        """robots.txt autorise-t-il cette URL ? En cas de doute : non."""
        hote = urllib.parse.urlsplit(url).netloc
        if hote in self._hotes_fermes:
            return False, 'hôte fermé après un refus'
        if hote not in self._robots:
            racine = urllib.parse.urlunsplit(
                (urllib.parse.urlsplit(url).scheme, hote, '/robots.txt', '', ''))
            lecteur = urllib.robotparser.RobotFileParser()
            lecteur.set_url(racine)
            try:
                code, texte = self._ouvre(racine)
                lecteur.parse(texte.splitlines() if code == 200 else [])
            except Exception as souci:                      # noqa: BLE001
                self.journal.ecris('robots_illisible', hote=hote, souci=str(souci))
                lecteur.parse([])
            self._robots[hote] = lecteur
        lecteur = self._robots[hote]
        if lecteur.can_fetch(self.agent, url):
            return True, None
        return False, 'interdit par robots.txt'

    # -- requête -------------------------------------------------------------

    def _ouvre_http(self, url):
        requete = urllib.request.Request(url, headers={
            'User-Agent': self.agent,
            'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9',
            'Accept-Language': 'fr-FR,fr;q=0.9',
        })
        with urllib.request.urlopen(requete, timeout=DELAI_LECTURE) as reponse:
            brut = reponse.read(self.taille_max)
            if brut[:2] == b'\x1f\x8b':
                brut = gzip.decompress(brut)
            jeu = reponse.headers.get_content_charset() or 'utf-8'
            return reponse.status, brut.decode(jeu, errors='replace')

    def hote_ferme(self, hote):
        return hote in self._hotes_fermes

    def sitemaps(self, site):
        """Sitemaps déclarés par le site (robots.txt), sinon l'emplacement usuel."""
        racine = urllib.parse.urlunsplit(urllib.parse.urlsplit(site)[:2] + ('/', '', ''))
        self.autorise(racine)
        lecteur = self._robots.get(urllib.parse.urlsplit(racine).netloc)
        declares = list(lecteur.site_maps() or []) if lecteur else []
        return declares or [urllib.parse.urljoin(racine, 'sitemap.xml')]

    def urls_du_sitemap(self, url, profondeur=PROFONDEUR_MAX_SITEMAP, vus=None):
        """Toutes les pages listées par un sitemap, index de sitemaps compris.

        Quand un index distingue un sitemap « produits », on ne lit que lui : les
        pages de blog, de magasins ou de recrutement n'ont pas de composition.
        """
        vus = set() if vus is None else vus
        if url in vus or profondeur < 0:
            return []
        vus.add(url)
        document = self.page(url)
        if not document:
            return []
        adresses = [html.unescape(a.strip()) for a in LOC.findall(document)]
        if not SITEMAP_INDEX.search(document):
            return adresses
        produits = [a for a in adresses if SITEMAP_PRODUITS.search(a)]
        pages = []
        for enfant in (produits or adresses):
            pages.extend(self.urls_du_sitemap(enfant, profondeur - 1, vus))
        return pages

    def _attends(self, hote):
        precedent = self._dernier_appel.get(hote)
        if precedent is not None:
            reste = self.delai - (time.monotonic() - precedent)
            if reste > 0:
                time.sleep(reste)
        self._dernier_appel[hote] = time.monotonic()

    def page(self, url):
        """Rend le HTML de la page, ou None. Ne lève jamais."""
        en_cache = self._lis_cache(url)
        if en_cache is not None:
            return en_cache

        permis, motif = self.autorise(url)
        if not permis:
            self.journal.ecris('ecartee', url=url, motif=motif)
            return None

        hote = urllib.parse.urlsplit(url).netloc
        for tentative in range(1, TENTATIVES_MAX + 1):
            self._attends(hote)
            try:
                code, texte = self._ouvre(url)
            except urllib.error.HTTPError as souci:
                if souci.code in CODES_REFUS:
                    self._hotes_fermes.add(hote)
                    self.journal.ecris('hote_ferme', url=url, code=souci.code)
                    return None
                self.journal.ecris('erreur', url=url, code=souci.code,
                                   tentative=tentative)
            except Exception as souci:                      # noqa: BLE001
                self.journal.ecris('erreur', url=url, souci=str(souci),
                                   tentative=tentative)
            else:
                if code == 200:
                    self._ecris_cache(url, texte)
                    self.journal.ecris('lue', url=url, octets=len(texte))
                    return texte
                if code in CODES_REFUS:
                    self._hotes_fermes.add(hote)
                    self.journal.ecris('hote_ferme', url=url, code=code)
                    return None
                self.journal.ecris('erreur', url=url, code=code, tentative=tentative)
            if tentative < TENTATIVES_MAX:
                time.sleep(DELAI_APRES_ERREUR)
        return None


# ── Extraction de la liste INCI dans une page ─────────────────────────────────
# C'est l'endroit où un robot se trompe : il attrape un paragraphe de marketing
# et le prend pour une composition. Trois garde-fous, dans l'ordre :
#   - on ne lit que ce qui suit un intitulé de composition ;
#   - on coupe au premier intitulé suivant ;
#   - on ne garde que si le texte RESSEMBLE à une liste INCI (voir `evalue`).

INTITULES = re.compile(
    r'(?:liste\s+)?(?:des\s+)?(?:ingr[ée]dients?|composition|inci|'
    r'ingredients?\s+list|full\s+ingredients?)\s*(?:inci)?\s*[:\-–—]?',
    re.I)
INTITULES_SUIVANTS = re.compile(
    r'\b(?:conseils?\s+d.utilisation|mode\s+d.emploi|utilisation|pr[ée]cautions|'
    r'avis|livraison|retour|partager|description|b[ée]n[ée]fices?|'
    r'caract[ée]ristiques|en\s+savoir\s+plus|produits?\s+(?:associ|similair))',
    re.I)

BALISES_MUETTES = re.compile(r'<(script|style|noscript|template)\b.*?</\1>',
                             re.I | re.S)
BALISE = re.compile(r'<[^>]+>')
SEPARATEUR_DE_BLOC = re.compile(
    r'</(?:p|div|li|td|th|tr|section|article|h[1-6]|br)\s*>|<br\s*/?>', re.I)


def texte_de_page(page):
    """HTML → texte, en gardant les frontières de blocs."""
    sans_script = BALISES_MUETTES.sub(' ', page or '')
    avec_sauts = SEPARATEUR_DE_BLOC.sub('\n', sans_script)
    brut = html.unescape(BALISE.sub(' ', avec_sauts))
    brut = brut.replace('\u00a0', ' ')
    lignes = [re.sub(r'[ \t]+', ' ', l).strip() for l in brut.split('\n')]
    return '\n'.join(l for l in lignes if l)


LONGUEUR_MIN_BLOC = 60
LONGUEUR_MAX_BLOC = 6000


SUITE_DE_LISTE = re.compile(r'^\s*(?:\[?\s*\+\s*/?\s*-|may\s+contain|peut\s+contenir)', re.I)


PART_CAPITALES_MIN = 0.85
LETTRES_MIN_CAPITALES = 8


def _en_capitales(ligne):
    lettres = [c for c in ligne if c.isalpha()]
    if len(lettres) < LETTRES_MIN_CAPITALES:
        return False
    return sum(c.isupper() for c in lettres) / len(lettres) >= PART_CAPITALES_MIN


def _premier_paragraphe(suite):
    """La liste INCI et rien d'autre.

    Une liste tient en un paragraphe. Elle ne se poursuit sur la ligne suivante
    que si la ligne s'achève sur un séparateur (liste découpée par des <br>) ou
    si la suite est la mention « peut contenir », qui fait partie de l'INCI.
    Sans cette coupure, le pied de page du site (menus, newsletter, mentions
    légales) se retrouvait accolé à la composition. Elle se poursuit aussi
    quand une liste en capitales est coupée au milieu d'un nom (« CETYL » /
    « ALCOHOL » chez Caudalie) : la ligne courante et la suivante sont alors
    toutes deux en capitales et la liste ne s'est pas close sur un point.
    """
    lignes = [l.strip() for l in suite.strip(' \n:-–—').split('\n')]
    lignes = [l for l in lignes if l]
    if not lignes:
        return ''
    paragraphe = lignes[0]
    for ligne in lignes[1:]:
        fin = paragraphe.rstrip()
        if (fin.endswith((',', ';', '/', '•')) or SUITE_DE_LISTE.match(ligne)
                or (not fin.endswith('.') and _en_capitales(paragraphe.split('\n')[-1])
                    and _en_capitales(ligne))):
            paragraphe += '\n' + ligne
        else:
            break
    return paragraphe.replace('\n', ' ')


# Données structurées schema.org (JSON-LD). Piège réel (caudalie.com, gamme
# Resveratrol-Lift) : la liste n'est pas dans le texte affiché mais dans
# « additionalProperty » : {"name": "Liste complète d'ingrédients", "value": …}.
JSON_LD = re.compile(r'<script[^>]+type=["\']application/ld\+json["\'][^>]*>(.*?)</script>',
                     re.I | re.S)
CLES_INGREDIENTS = re.compile(r'^(?:ingredients?|inci|composition)$', re.I)
PROFONDEUR_MAX_JSON = 12


def _valeurs_ingredients(noeud, profondeur=0):
    if profondeur > PROFONDEUR_MAX_JSON:
        return
    if isinstance(noeud, list):
        for element in noeud:
            yield from _valeurs_ingredients(element, profondeur + 1)
    elif isinstance(noeud, dict):
        nom, valeur = noeud.get('name'), noeud.get('value')
        if isinstance(nom, str) and isinstance(valeur, str) and INTITULES.search(nom):
            yield valeur
        for cle, enfant in noeud.items():
            if isinstance(enfant, str) and CLES_INGREDIENTS.match(cle):
                yield enfant
            elif isinstance(enfant, (dict, list)):
                yield from _valeurs_ingredients(enfant, profondeur + 1)


def blocs_json_ld(page):
    """Listes d'ingrédients déclarées dans les données structurées de la page."""
    trouves = []
    for brut in JSON_LD.findall(page):
        try:
            donnees = json.loads(html.unescape(brut.strip()))
        except ValueError:
            continue
        for valeur in _valeurs_ingredients(donnees):
            valeur = re.sub(r'\s+', ' ', html.unescape(valeur)).strip()
            if len(valeur) >= LONGUEUR_MIN_BLOC and valeur not in trouves:
                trouves.append(valeur)
    return trouves


def blocs_candidats(page):
    """Morceaux de texte qui suivent un intitulé de composition, données
    structurées comprises."""
    texte = texte_de_page(page)
    trouves = blocs_json_ld(page)
    for marque in INTITULES.finditer(texte):
        suite = texte[marque.end():marque.end() + LONGUEUR_MAX_BLOC]
        arret = INTITULES_SUIVANTS.search(suite)
        if arret:
            suite = suite[:arret.start()]
        suite = _premier_paragraphe(suite)
        # Piège réel (NUXE) : la rubrique « Ingrédients » commence par du
        # marketing — « Principaux actifs d'origine naturelle dont : 7 huiles
        # végétales… » — puis « INGREDIENTS : » et la vraie liste. Un intitulé
        # à l'intérieur du bloc signale que ce qui le précède n'est pas la liste.
        internes = list(INTITULES.finditer(suite))
        if internes:
            suite = suite[internes[-1].end():]
        suite = suite.strip(' \n:-–—')
        if len(suite) >= LONGUEUR_MIN_BLOC and suite not in trouves:
            trouves.append(suite)
    return trouves


# ── Notation d'un candidat ───────────────────────────────────────────────────
# Ces seuils ne sont pas là pour trier le bon du moins bon : ils sont là pour
# jeter ce qui n'est PAS une liste INCI. Un candidat qui passe est seulement
# recevable ; il reste à l'arbitrage de décider.

INGREDIENTS_MINIMUM = 5
PART_RECONNUE_MINIMUM = 0.60
PART_FRANCAIS_MAXIMUM = 0.50
PART_ALPHABETIQUE_MAXIMUM = 0.92
# Le nom INCI le plus long d'usage courant tient en une dizaine de mots
# (« Hydroxyethyl Acrylate/Sodium Acryloyldimethyl Taurate Copolymer ») ; au-delà,
# c'est une phrase.
MOTS_MAX_PAR_INGREDIENT = 12


def evalue(texte, lexique=None):
    """Rend (recevable, motifs de refus, mesures). N'écrit rien."""
    mesures = inci.qualite(texte, lexique=lexique)
    refus = []
    if mesures['nb'] < INGREDIENTS_MINIMUM:
        refus.append(f"{mesures['nb']} ingrédients : trop court pour une liste INCI")
    if lexique is not None and mesures['reconnus'] < PART_RECONNUE_MINIMUM:
        refus.append(f"{mesures['reconnus']:.0%} seulement du vocabulaire INCI "
                     f"reconnu : ce n'est probablement pas une composition")
    if mesures['francais'] > PART_FRANCAIS_MAXIMUM:
        refus.append('texte en français : traduction, pas la liste INCI '
                     '(consigne n°2)')
    if mesures['alphabetique'] >= PART_ALPHABETIQUE_MAXIMUM:
        refus.append("liste triée par ordre alphabétique : l'ordre officiel, "
                     "donc l'information de concentration, est perdu")
    if mesures['pas_une_liste']:
        refus.append('la page signale elle-même une liste indicative')
    phrases = [i for i in inci.ingredients(texte) if len(i.split()) > MOTS_MAX_PAR_INGREDIENT]
    if phrases:
        refus.append(f'texte descriptif mêlé à la liste (« {phrases[0][:50]}… ») : '
                     f'ce n\'est pas un nom d\'ingrédient')
    return not refus, refus, mesures


# Référence interne de formule en fin de liste, « [N4905/D] » chez NUXE : ce
# n'est pas un ingrédient, mais elle date la formule. On la garde à côté.
# Caudalie l'écrit en chiffres et entre parenthèses : « (290/022) » ; Clarins
# « [01S4492] », « [V3237B1] » ou « [01M2827-00] ».
CODE_FORMULE = re.compile(
    r'\[\s*([A-Z0-9]{1,3}\d{3,6}[A-Z0-9]{0,2}(?:\s*[-/]\s*[A-Z0-9]{1,3})?)\s*\]'
    r'|\(\s*(\d{2,4}\s*/\s*\d{2,4})\s*\)\s*\.?\s*$')


# Clarins sépare les ingrédients par des points : « AQUA/WATER/EAU. GLYCERIN.
# BETAINE. » Lue telle quelle, la liste n'avait qu'un ingrédient. On ne remplace
# le point que s'il est manifestement le séparateur : nombreux points suivis
# d'une capitale, quasiment pas de virgules (1,2-HEXANEDIOL en garde une).
POINT_SEPARATEUR = re.compile(r'\.\s+(?=[A-Z0-9(])')
POINTS_SEPARATEURS_MIN = 5
VIRGULES_PAR_POINT_MAX = 0.25


def _separateur_point(bloc):
    points = len(POINT_SEPARATEUR.findall(bloc))
    virgules = len(re.findall(r',\s', bloc))
    if points >= POINTS_SEPARATEURS_MIN and virgules <= points * VIRGULES_PAR_POINT_MAX:
        return POINT_SEPARATEUR.sub(', ', bloc)
    return bloc


def candidats_de_page(page, url, lexique=None):
    """Tous les candidats recevables d'une page, le meilleur en premier."""
    trouves = []
    for bloc in blocs_candidats(page):
        reference = CODE_FORMULE.search(bloc)
        texte = inci.pour_ecriture(_separateur_point(CODE_FORMULE.sub('', bloc)))
        recevable, refus, mesures = evalue(texte, lexique)
        trouves.append({
            'url': url,
            'domaine': urllib.parse.urlsplit(url).netloc.removeprefix('www.'),
            'composition': texte,
            'reference_formule': (reference.group(1) or reference.group(2)) if reference else None,
            'recevable': recevable,
            'refus': refus,
            'mesures': {c: mesures[c] for c in
                        ('nb', 'reconnus', 'coquilles', 'francais',
                         'alphabetique', 'mojibake', 'doublons')},
        })
    trouves.sort(key=lambda c: (not c['recevable'], c['mesures']['coquilles'],
                                -c['mesures']['reconnus']))
    return trouves


# ── Rapprochement page ↔ fiche produit ───────────────────────────────────────
# JAMAIS par la composition : Rétinol 0,2 %, 0,5 % et 1 % partagent la même
# liste INCI, et c'est ainsi que trois produits se sont vu proposer le même
# code-barres. On rapproche par la marque et la dénomination, et on vérifie que
# les marqueurs de variante (teinte, SPF, enfant, dosage) concordent.

MOTS_VIDES = {'de', 'du', 'des', 'la', 'le', 'les', 'ml', 'g', 'kg', 'cl', 'l',
              'pour', 'aux', 'au', 'et', 'en', 'x', 'tb', 'fl', 'pot', 'tube'}


# Abréviations des libellés parapharmacie que la tolérance aux préfixes ne
# rattrape pas (elles abrègent par consonnes : « HLE » pour huile). Les autres,
# « HYD », « NETT », « DEMAQ », « MASQ », sont des débuts de mot et passent déjà.
ABREVIATIONS = {
    'hle': 'huile', 'hles': 'huiles', 'cr': 'creme', 'cre': 'creme', 'lt': 'lait',
    'yx': 'yeux', 'shp': 'shampooing', 'shamp': 'shampooing', 'desod': 'deodorant',
}


def mots_cles(libelle):
    texte = inci.sans_accents(str(libelle or '')).lower()
    mots = (ABREVIATIONS.get(m, m) for m in re.findall(r'[a-z]+', texte))
    return {m for m in mots if len(m) >= 3 and m not in MOTS_VIDES}


LONGUEUR_MIN_ABREVIATION = 3
TEXTURES = {'fluide': 'fluide', 'riche': 'riche', 'legere': 'legere', 'leger': 'legere',
            'onctueuse': 'onctueuse', 'onctueux': 'onctueuse', 'fondante': 'fondante',
            'fondant': 'fondante', 'mat': 'mat', 'matifiante': 'mat', 'matifiant': 'mat'}


def textures(libelle):
    mots = re.findall(r'[a-z]+', inci.sans_accents(str(libelle or '')).lower())
    return {TEXTURES[m] for m in mots if m in TEXTURES}


def _apparies(mots_a, mots_b):
    """Mots de A et de B qui se retrouvent de l'autre côté, abréviations comprises."""
    pris_a, pris_b = set(), set()
    for a in mots_a:
        for b in mots_b:
            court, long = (a, b) if len(a) <= len(b) else (b, a)
            if a == b or (len(court) >= LONGUEUR_MIN_ABREVIATION
                          and long.startswith(court)):
                pris_a.add(a)
                pris_b.add(b)
    return pris_a, pris_b


def mots_communs(mots_a, mots_b):
    """Mots partagés, abréviations comprises.

    Les libellés du catalogue sont abrégés (« ZENIAC GEL NET PURIF HT 200ML1 »)
    là où les sites écrivent en toutes lettres (« gel nettoyant purifiant ») :
    sans cette tolérance, le rapprochement raterait la moitié des fiches.
    """
    pris_a, pris_b = _apparies(mots_a, mots_b)
    return {max(a, b, key=len) for a in pris_a for b in pris_b
            if a == b or a.startswith(b) or b.startswith(a)}


# Ce que le produit EST et OÙ il s'applique. Un nom de gamme (« Rêve de Miel »)
# couvre des dizaines de formules : baume lèvres, crème mains, gel douche.
# Si les deux libellés nomment un type ou une zone, ce doivent être les mêmes :
# « Crème fraîche masque » est un masque, pas la crème de la même gamme.
TYPES = ('creme', 'baume', 'gel', 'huile', 'lait', 'serum', 'masque', 'lotion',
         'eau', 'mousse', 'spray', 'brume', 'stick', 'savon', 'gommage',
         'shampooing', 'deodorant', 'poudre', 'patch')
ZONES = ('visage', 'corps', 'mains', 'pieds', 'levres', 'yeux', 'cheveux', 'ongles')


SYNONYMES_FAMILLE = {'regard': 'yeux', 'paupieres': 'yeux', 'cils': 'yeux',
                     'buste': 'corps', 'jambes': 'corps', 'body': 'corps',
                     'shower': 'gel', 'douche': 'gel', 'cream': 'creme', 'oil': 'huile'}


def _familles(mots, familles):
    trouves = set()
    for mot in mots:
        if SYNONYMES_FAMILLE.get(mot) in familles:
            trouves.add(SYNONYMES_FAMILLE[mot])
            continue
        for famille in familles:
            if mot == famille or (len(mot) >= LONGUEUR_MIN_ABREVIATION
                                  and famille.startswith(mot)):
                trouves.add(famille)
    return trouves


# Relecture du passage réel sur clarins.fr : « NUTR-LUM JR » (jour) attribué à
# la crème de NUIT, « MULTI-ACTIVE N » (nuit) à celle de jour, « EXTRA-FIRMING
# PS » (peaux sèches) à la version « toutes peaux », quatre teintes de BB crème
# à une seule liste. Les libellés abrègent ces marqueurs en une ou deux lettres
# (J, JR, N, PS, PN, TP), que mots_cles écarte : on les lit à part, côté fiche
# seulement — côté page, « J'adore » ou « n° » ne veulent rien dire.
NUIT_PAGE = re.compile(r'\b(?:nuit|night)\b')
NUIT_FICHE = re.compile(r'\b(?:nuit|night|nt|n)\b')

TYPES_DE_PEAU = (
    ('tres_seche', r'\btres\s+seches?\b', r'\bpts\b'),
    ('seche', r'\bseches?\b', r'\bps\b'),
    ('normale', r'\bnormales?\b', r'\bpn\b'),
    ('mixte', r'\bmixtes?\b', r'\bpmg?\b'),
    ('grasse', r'\bgrasses?\b', r'\bpg\b|\bpmg\b'),
    ('toutes', r'\btoutes\s+peaux\b|\btous\s+types\b', r'\btp\b'),
    ('deshydratee', r'\bdeshydrat\w*', None),
    ('sensible', r'\bsensibles?\b', None),
)

MOTS_DE_TEINT = {'bb', 'cc', 'fond', 'teint', 'fdt', 'correcteur', 'anticernes',
                 'poudre', 'blush', 'rouge', 'gloss', 'enlumineur', 'foundation'}
CODE_DE_TEINTE = re.compile(r'\b(0\d{1,2})\s?([a-z])?\b|\b(\d{2,3}[a-z])\b')


def _texte_simple(texte):
    return re.sub(r'[^a-z0-9]+', ' ', inci.sans_accents(str(texte or '')).lower())


def _de_nuit(texte, cote_fiche):
    return bool((NUIT_FICHE if cote_fiche else NUIT_PAGE).search(_texte_simple(texte)))


def types_de_peau(texte, cote_fiche=False):
    reste = _texte_simple(texte)
    trouves = set()
    for nom, en_clair, abrege in TYPES_DE_PEAU:
        motifs = [en_clair] + ([abrege] if cote_fiche and abrege else [])
        for motif in motifs:
            if re.search(motif, reste):
                trouves.add(nom)
                reste = re.sub(motif, ' ', reste)
    return trouves


def teinte_de_maquillage(libelle):
    """Code de teinte d'un produit de teint (« BB ... 01L »), sinon None."""
    texte = _texte_simple(libelle)
    if not MOTS_DE_TEINT & set(texte.split()):
        return None
    code = CODE_DE_TEINTE.search(texte)
    if not code:
        return None
    return ''.join(g for g in code.groups() if g)


def _marqueurs_abreges(libelle_page, libelle_fiche, url):
    """Motif de refus si jour/nuit, type de peau ou teinte divergent, sinon None."""
    chemin = urllib.parse.unquote(urllib.parse.urlsplit(url).path) if url else ''
    page = f'{libelle_page} {chemin}'
    if _de_nuit(page, False) != _de_nuit(libelle_fiche, True):
        return ('jour / nuit différent : deux formules de la même gamme')
    # L'adresse sert à contredire un type de peau que le libellé donne ; seule,
    # elle ne suffit pas à refuser : « baume-corps-...-peaux-seches » est le
    # seul baume de la gamme, son titre ne parle d'aucun type de peau.
    peau_fiche = types_de_peau(libelle_fiche, cote_fiche=True)
    peau_page = types_de_peau(page if peau_fiche else libelle_page)
    if peau_page and peau_page != peau_fiche:
        return (f'type de peau différent ({sorted(peau_page)} / '
                f'{sorted(peau_fiche) or "non précisé"}) : la gamme a plusieurs formules')
    teinte = teinte_de_maquillage(libelle_fiche)
    if teinte and teinte not in _texte_simple(page).replace(' ', ''):
        return (f'teinte {teinte.upper()} : la page ne donne pas la liste de cette '
                f'teinte (les pigments changent d\'une teinte à l\'autre)')
    return None


# Seuils de rapprochement page ↔ fiche. Ils sont volontairement exigeants : la
# page d'un site de marque vaut source officielle, une erreur d'attribution
# écrirait donc la composition d'un produit sur un autre.
# Relecture du premier passage réel (nuxe.com, 18 attributions) : 7 fausses, et
# chaque fois le mot du libellé absent de la page était CELUI qui distingue le
# produit — « Baume PRODIGieux » attribué au baume Rêve de Miel, « Lait corps
# PÊCHE/CARAMEL » au lait apaisant, « BIO Beauté » à la Crème fraîche. D'où
# l'exigence : tous les mots du libellé, sauf ceux qui ne changent pas la formule.
COUVERTURE_FICHE_MIN = 1.0    # part des mots du libellé retrouvés dans la page
COUVERTURE_PAGE_MIN = 0.50    # part des mots du titre retrouvés dans le libellé
MOTS_COMMUNS_MIN = 2
MARGE_AMBIGUITE = 0.90        # le second à 90 % du premier : on ne choisit pas


# Mots d'un libellé qui ne disent rien de la formule : un duo de deux flacons
# identiques, une recharge, ont la composition du produit seul.
MOTS_SANS_EFFET_SUR_LA_FORMULE = {'duo', 'recharge', 'rech', 'eco', 'format', 'voyage'}
# « + » après un chiffre est un indice de protection (« SPF50+ »), pas un ajout.
PLUSIEURS_PRODUITS = re.compile(r'(?<![\d+])\+|\b(?:coffret|kit|routine|trousse|set)\b', re.I)


def evalue_correspondance(libelle_page, libelle_fiche, marque, url=None):
    """Rend (verdict, motif, score entre 0 et 1). `url` : adresse de la page,
    dont les mots précisent parfois le type de peau (« ...-toutes-peaux/ »)."""
    import verification
    if PLUSIEURS_PRODUITS.search(inci.sans_accents(str(libelle_fiche or ''))):
        return False, ('la fiche réunit plusieurs produits (coffret, « + ») : '
                       'aucune page unique ne la décrit'), 0.0
    mots_marque = mots_cles(marque)
    mots_page = mots_cles(libelle_page) - mots_marque
    mots_fiche = mots_cles(libelle_fiche) - mots_marque - MOTS_SANS_EFFET_SUR_LA_FORMULE
    if not mots_page or not mots_fiche:
        return False, 'libellé inexploitable', 0.0
    pris_page, _ = _apparies(mots_page, mots_fiche)
    # Le nom de gamme manque souvent au titre mais figure dans l'adresse :
    # « Masque Peeling à l'Acide Glycolique » / « …-glycolique-vinoperfect-328 ».
    # L'adresse peut donc justifier un mot du libellé ; la part du TITRE couverte
    # par le libellé, elle, reste calculée sur le titre seul.
    _, pris_fiche = _apparies(mots_page | mots_du_produit_dans_l_adresse(url) - mots_marque,
                              mots_fiche)
    if len(pris_fiche) < min(MOTS_COMMUNS_MIN, len(mots_fiche)):
        return False, f'dénominations trop éloignées ({sorted(pris_fiche)})', 0.0
    couverture_fiche = len(pris_fiche) / len(mots_fiche)
    couverture_page = len(pris_page) / len(mots_page)
    if couverture_fiche < COUVERTURE_FICHE_MIN:
        manquants = sorted(mots_fiche - pris_fiche)
        return False, (f'mot(s) du libellé absent(s) de la page : {", ".join(manquants)} '
                       f'— souvent ce qui distingue le produit'), 0.0
    if couverture_page < COUVERTURE_PAGE_MIN:
        return False, (f'titre de la page couvert à {couverture_page:.0%} seulement'), 0.0

    for nom, familles in (('type de produit', TYPES), ('zone', ZONES)):
        cote_page, cote_fiche = _familles(mots_page, familles), _familles(mots_fiche, familles)
        if cote_page and cote_fiche and cote_page != cote_fiche:
            return False, (f'{nom} différent ({sorted(cote_page)} / {sorted(cote_fiche)})'), 0.0
    # Un libellé sans zone désigne d'ordinaire un soin du visage. Piège réel
    # (caudalie.com) : « VINOPERFECT CR JR EC A-TAC » (crème de jour) attribuée
    # à la « Crème Mains Anti-Taches ».
    # Exception : tout le reste du titre se retrouve dans le libellé — « Baume-
    # Huile Hydratant "Tonic" - Corps » pour « BAUME-HLE HYDRATANT "TONIC" » :
    # c'est le même nom, la zone en plus.
    zones_page = _familles(mots_page, ZONES)
    hors_zone = {m for m in mots_page if not _familles({m}, ZONES)}
    if (zones_page and 'visage' not in zones_page and not _familles(mots_fiche, ZONES)
            and not hors_zone <= pris_page):
        return False, (f'zone différente ({sorted(zones_page)} / non précisée, '
                       f'donc visage d\'ordinaire)'), 0.0

    divergence = _marqueurs_abreges(libelle_page, libelle_fiche, url)
    if divergence:
        return False, divergence, 0.0

    variantes_page = verification.variantes(libelle_page)
    variantes_fiche = verification.variantes(libelle_fiche)
    # Un marqueur présent d'un seul côté est une différence, pas un oubli :
    # « Photoderm KID » et « Photoderm » sont deux produits. Dans le doute on
    # refuse, et la marque sera sollicitée — c'est le sens de la consigne n°3.
    for nom in ('teinte', 'enfant', 'spf', 'dosage'):
        # « bronzant » / « bronzante » : le même marqueur accordé autrement.
        a = {m.rstrip('es') for m in variantes_page[nom]}
        b = {m.rstrip('es') for m in variantes_fiche[nom]}
        if a != b:
            return False, (f'variante « {nom} » différente ({sorted(a) or "aucune"} / '
                           f'{sorted(b) or "aucune"}) : consigne n°3'), 0.0
    # « Crème fraîche riche » et « Crème fraîche fluide » : même gamme, deux
    # formules. Ici l'absence d'un côté n'est pas une différence (les libellés
    # abrégés l'omettent souvent) ; l'ambiguïté se règle à l'attribution.
    texture_page, texture_fiche = textures(libelle_page), textures(libelle_fiche)
    if texture_page and texture_fiche and texture_page != texture_fiche:
        return False, (f'texture différente ({sorted(texture_page)} / '
                       f'{sorted(texture_fiche)}) : deux formules de la même gamme'), 0.0
    score = couverture_fiche * couverture_page
    return True, (f'libellé couvert à {couverture_fiche:.0%}, titre à '
                  f'{couverture_page:.0%}'), score



# Ce que la relecture humaine doit regarder, sans que le robot puisse trancher.
# Relecture réelle (clarins.fr, caudalie.com) : « Multi-Active à la Niacinamide »,
# « Bright Plus [Advanced] », « Masque-crème à la Centella » sont des relances
# récentes ; le libellé du catalogue, plus ancien, peut désigner la formule
# d'avant. Et les sites eux-mêmes ont des fautes de frappe (« AQUAMATER/EAU »).
ACTIFS_DE_RELANCE = ('niacinamide', 'retinol', 'vitamine', 'hyaluronique', 'collagen',
                     'collagene', 'peptide', 'centella', 'bakuchiol', 'aloe', 'advanced',
                     'ceramide', 'azelaique', 'salicylique', 'glycolique', 'mandelique',
                     'squalane', 'probiotique')


NOUVELLE_FORMULE_ANNONCEE = re.compile(
    r'nouvelle\s+(?:formule|formulation|gamme|version)|reformul|new\s+formula', re.I)


def annonce_nouvelle_formule(page):
    return bool(NOUVELLE_FORMULE_ANNONCEE.search(texte_de_page(page)))


def points_a_verifier(page, libelle_fiche):
    points = []
    if page.get('annonce_nouvelle_formule'):
        points.append('la page annonce une nouvelle formule ou une nouvelle gamme : '
                      'vérifier que la fiche ne désigne pas l\'ancienne')
    coquilles = (page.get('mesures') or {}).get('coquilles') or 0
    if coquilles:
        points.append(f'{coquilles} coquille(s) dans la liste du site : la corriger '
                      f'd\'après l\'emballage, ne pas la recopier telle quelle')
    chemin = urllib.parse.unquote(urllib.parse.urlsplit(page.get('url') or '').path)
    mots_page = mots_cles(f"{page.get('titre') or ''} {re.sub(r'[/_.-]+', ' ', chemin)}")
    _, pris = _apparies(mots_cles(libelle_fiche), mots_page)
    nouveaux = sorted(m for m in mots_page - pris
                      if any(m.startswith(actif) for actif in ACTIFS_DE_RELANCE))
    if nouveaux:
        points.append(f'la page met en avant {", ".join(nouveaux)}, absent du libellé : '
                      f'reformulation récente possible, vérifier que la fiche ne '
                      f'désigne pas l\'ancienne formule')
    return points

def correspond(libelle_page, libelle_fiche, marque, url=None):
    """La page décrit-elle bien CE produit ? Rend (verdict, motif)."""
    verdict, motif, _ = evalue_correspondance(libelle_page, libelle_fiche, marque, url)
    return verdict, motif


# ── Statut d'une source ──────────────────────────────────────────────────────

LONGUEUR_MIN_MARQUE = 4
SUFFIXES_A_DEUX_NIVEAUX = {
    'co.uk', 'com.au', 'co.jp', 'com.br', 'co.za', 'com.tr', 'com.mx',
    'co.kr', 'com.es', 'co.it', 'com.cn', 'co.nz', 'com.pl',
}


def est_site_de_marque(domaine, marque):
    """Le domaine appartient-il à la marque ? (source officielle, consigne n°4)

    On compare le nom de la marque au domaine enregistré, pas à n'importe quelle
    étiquette : « fr.caudalie.com » est bien Caudalie, « caudalie.revendeur.fr »
    ne l'est pas. Un site de marque vaut source officielle, donc une seule
    source suffit ; une parapharmacie, non.
    """
    racine = re.sub(r'[^a-z0-9]', '', inci.sans_accents(str(marque or '')).lower())
    if len(racine) < LONGUEUR_MIN_MARQUE:
        return False
    etiquettes = (domaine or '').lower().strip('.').split('.')
    if len(etiquettes) >= 3 and '.'.join(etiquettes[-2:]) in SUFFIXES_A_DEUX_NIVEAUX:
        enregistre = etiquettes[-3]
    elif len(etiquettes) >= 2:
        enregistre = etiquettes[-2]
    else:
        enregistre = etiquettes[0] if etiquettes else ''
    return racine in re.sub(r'[^a-z0-9]', '', enregistre)


# ── Découverte des pages produit d'une marque ────────────────────────────────
# Les sites de marque ne publient pas d'EAN : c'est pour cela que la chaîne de
# Momo ne les a jamais lus. On part donc de l'autre bout : la liste des pages
# que le site publie lui-même pour les robots (sitemap), filtrée par la
# ressemblance entre l'adresse de la page et les libellés des fiches à remplir.

TITRE_H1 = re.compile(r'<h1\b[^>]*>(.*?)</h1>', re.I | re.S)
TITRE_OG = re.compile(r'<meta[^>]+property=["\']og:title["\'][^>]+content=["\']([^"\']+)',
                      re.I)
TITRE_HTML = re.compile(r'<title\b[^>]*>(.*?)</title>', re.I | re.S)
SOUS_DOMAINE_FR = re.compile(r'^fr[.-]', re.I)
SEGMENT_FR = re.compile(r'^fr(?:[-_]fr)?$', re.I)
MOTS_COMMUNS_MIN_ADRESSE = 2


def titre_de_page(page):
    """Nom du produit tel que la page l'affiche : h1, sinon og:title, sinon title."""
    for motif in (TITRE_H1, TITRE_OG, TITRE_HTML):
        trouve = motif.search(page or '')
        if trouve:
            texte = html.unescape(BALISE.sub(' ', trouve.group(1)))
            texte = re.sub(r'\s+', ' ', texte).strip()
            if texte:
                return texte
    return ''


MOTS_MIN_SEGMENT_PRODUIT = 3


def mots_du_produit_dans_l_adresse(url):
    """Mots du segment d'adresse qui nomme le produit (le plus long), sinon rien.

    Les autres segments sont des rubriques (« soins-visage », « p », « CS0024 »)
    qui ajouteraient des mots sans rapport avec le produit.
    """
    if not url:
        return set()
    chemin = urllib.parse.unquote(urllib.parse.urlsplit(url).path)
    segments = [re.sub(r'\.[a-z]{2,5}$', '', seg) for seg in chemin.split('/')]
    segments = [seg for seg in segments if len(re.split(r'[-_]+', seg)) >= MOTS_MIN_SEGMENT_PRODUIT]
    if not segments:
        return set()
    produit = max(segments, key=lambda seg: len(re.split(r'[-_]+', seg)))
    return mots_cles(re.sub(r'[-_]+', ' ', produit))


def mots_d_adresse(url):
    chemin = urllib.parse.unquote(urllib.parse.urlsplit(url).path)
    return mots_cles(re.sub(r'[/_\-.]+', ' ', chemin))


def pages_francaises(urls):
    """Les pages en français si le site en a ; sinon toutes."""
    def en_francais(url):
        morceaux = urllib.parse.urlsplit(url)
        return bool(SOUS_DOMAINE_FR.match(morceaux.netloc)
                    or any(SEGMENT_FR.match(segment) for segment in morceaux.path.split('/')))
    francaises = [u for u in urls if en_francais(u)]
    return francaises or list(urls)


def preselectionne(urls, fiches, marque, limite=None):
    """Adresses qui ressemblent à au moins une fiche, les plus proches d'abord.

    Sert à ne pas télécharger tout un site : sur une marque de 300 produits, le
    sitemap liste souvent des milliers de pages (blog, magasins, catégories).
    """
    vocabulaires = [mots_cles(f['libelle']) - mots_cles(marque) for f in fiches]
    notees = []
    for url in dict.fromkeys(urls):
        mots = mots_d_adresse(url) - mots_cles(marque)
        if not mots:
            continue
        meilleur = max((len(mots_communs(mots, v)) for v in vocabulaires if v), default=0)
        if meilleur >= MOTS_COMMUNS_MIN_ADRESSE:
            notees.append((meilleur, url))
    notees.sort(key=lambda couple: -couple[0])
    retenues = [url for _, url in notees]
    return retenues[:limite] if limite else retenues


def attribue(pages, fiches, marque):
    """Associe à chaque fiche LA page qui la décrit, ou rien.

    `pages`  : [{'url', 'titre', ...}] — pages lues et porteuses d'une liste INCI
    `fiches` : [{'id', 'libelle'}]

    Une fiche n'obtient une page que si une seule page lui correspond, ou si la
    meilleure dépasse nettement les autres. À égalité entre deux pages, on ne
    choisit pas : « Crème fraîche » face à « riche » et « fluide », c'est
    exactement la consigne n°3. Plusieurs fiches peuvent en revanche recevoir
    la même page : ce sont les formats d'un même produit (30 ml / 50 ml).

    Rend {id: (page ou None, verdict, motif)}.
    """
    resultat = {}
    for fiche in fiches:
        notees = []
        refus = []
        for page in pages:
            bon, motif, score = evalue_correspondance(page['titre'], fiche['libelle'], marque,
                                                       page.get('url'))
            if bon:
                notees.append((score, page))
            elif any(m in motif for m in ('variante', 'texture', 'type', 'zone',
                                          'nuit', 'teinte')):
                refus.append(motif)
        if not notees:
            motif = refus[0] if refus else 'aucune page du site ne correspond'
            resultat[fiche['id']] = (None, 'sans_page', motif)
            continue
        notees.sort(key=lambda couple: -couple[0])
        ex_aequo = [p for score, p in notees if score >= MARGE_AMBIGUITE * notees[0][0]]
        if len(ex_aequo) > 1:
            # Plusieurs pages, mais une seule formule (le même produit en 30 ml et
            # 400 ml) : l'hésitation ne porte pas sur la composition.
            formules = {tuple(inci.cles_principales(p['composition'])) for p in ex_aequo}
            if len(formules) == 1:
                resultat[fiche['id']] = (ex_aequo[0], 'attribuee',
                                         f'{len(ex_aequo)} pages plausibles, toutes avec '
                                         f'la même composition (formats d\'un même produit)')
                continue
            titres = ' / '.join(p['titre'][:40] for p in ex_aequo[:3])
            resultat[fiche['id']] = (None, 'ambigu',
                                     f'{len(ex_aequo)} pages également plausibles, '
                                     f'compositions différentes : {titres}')
            continue
        score, page = notees[0]
        _, motif = correspond(page['titre'], fiche['libelle'], marque, page.get('url'))
        resultat[fiche['id']] = (page, 'attribuee', motif)

    # « NF » = nouvelle formule. Si une fiche porte la mention et une autre, même
    # page, ne la porte pas, cette dernière est l'ANCIENNE formule — or le site
    # ne montre que l'actuelle. Consigne n°3 : on ne transpose pas.
    par_page = defaultdict(list)
    for fiche in fiches:
        page = resultat[fiche['id']][0]
        if page:
            par_page[page['url']].append(fiche)
    for groupe in par_page.values():
        nouvelles = [f for f in groupe if NOUVELLE_FORMULE.search(f['libelle'])]
        if not nouvelles:
            continue
        for fiche in groupe:
            if fiche not in nouvelles:
                resultat[fiche['id']] = (None, 'ambigu',
                                         'ancienne formule probable : une autre référence '
                                         'du même produit porte la mention NF')
    return resultat


NOUVELLE_FORMULE = re.compile(r'\b(?:nf|nouvelle\s+formule|new\s+formula)\b', re.I)
