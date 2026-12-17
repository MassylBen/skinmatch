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
TAILLE_MAX = 3 * 1024 * 1024    # une fiche produit tient largement dedans

# Codes qui disent « n'insiste pas » : on arrête l'hôte pour la session.
CODES_REFUS = (401, 403, 429, 451)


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
            'Accept': 'text/html,application/xhtml+xml',
            'Accept-Language': 'fr-FR,fr;q=0.9',
        })
        with urllib.request.urlopen(requete, timeout=DELAI_LECTURE) as reponse:
            brut = reponse.read(TAILLE_MAX)
            jeu = reponse.headers.get_content_charset() or 'utf-8'
            return reponse.status, brut.decode(jeu, errors='replace')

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


def blocs_candidats(page):
    """Morceaux de texte qui suivent un intitulé de composition."""
    texte = texte_de_page(page)
    trouves = []
    for marque in INTITULES.finditer(texte):
        suite = texte[marque.end():marque.end() + LONGUEUR_MAX_BLOC]
        arret = INTITULES_SUIVANTS.search(suite)
        if arret:
            suite = suite[:arret.start()]
        # Une liste INCI ne contient pas de phrase : on coupe au premier point
        # suivi d'une majuscule et d'un verbe, c'est-à-dire au premier texte.
        suite = re.split(r'\n{2,}', suite)[0].strip(' \n:-–—')
        if len(suite) >= LONGUEUR_MIN_BLOC:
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
    return not refus, refus, mesures


def candidats_de_page(page, url, lexique=None):
    """Tous les candidats recevables d'une page, le meilleur en premier."""
    trouves = []
    for bloc in blocs_candidats(page):
        texte = inci.pour_ecriture(bloc)
        recevable, refus, mesures = evalue(texte, lexique)
        trouves.append({
            'url': url,
            'domaine': urllib.parse.urlsplit(url).netloc.removeprefix('www.'),
            'composition': texte,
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


def mots_cles(libelle):
    texte = inci.sans_accents(str(libelle or '')).lower()
    return {m for m in re.findall(r'[a-z]{3,}', texte) if m not in MOTS_VIDES}


LONGUEUR_MIN_ABREVIATION = 3


def mots_communs(mots_a, mots_b):
    """Mots partagés, abréviations comprises.

    Les libellés du catalogue sont abrégés (« ZENIAC GEL NET PURIF HT 200ML1 »)
    là où les sites écrivent en toutes lettres (« gel nettoyant purifiant ») :
    sans cette tolérance, le rapprochement raterait la moitié des fiches.
    """
    communs = set()
    for a in mots_a:
        for b in mots_b:
            court, long = (a, b) if len(a) <= len(b) else (b, a)
            if a == b or (len(court) >= LONGUEUR_MIN_ABREVIATION
                          and long.startswith(court)):
                communs.add(long)
    return communs


def correspond(libelle_page, libelle_fiche, marque):
    """La page décrit-elle bien CE produit ? Rend (verdict, motif)."""
    import verification
    mots_page = mots_cles(libelle_page) - mots_cles(marque)
    mots_fiche = mots_cles(libelle_fiche) - mots_cles(marque)
    if not mots_page or not mots_fiche:
        return False, 'libellé inexploitable'
    communs = mots_communs(mots_page, mots_fiche)
    if len(communs) < min(2, len(mots_fiche)):
        return False, f'dénominations trop éloignées ({sorted(communs)})'

    variantes_page = verification.variantes(libelle_page)
    variantes_fiche = verification.variantes(libelle_fiche)
    # Un marqueur présent d'un seul côté est une différence, pas un oubli :
    # « Photoderm KID » et « Photoderm » sont deux produits. Dans le doute on
    # refuse, et la marque sera sollicitée — c'est le sens de la consigne n°3.
    for nom in ('teinte', 'enfant', 'spf', 'dosage'):
        a, b = variantes_page[nom], variantes_fiche[nom]
        if a != b:
            return False, (f'variante « {nom} » différente ({sorted(a) or "aucune"} / '
                           f'{sorted(b) or "aucune"}) : consigne n°3')
    return True, f'{len(communs)} mots de dénomination en commun'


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
