"""Statut commercial d'une fiche d'après VIDAL, établi par le code EAN seul.

Une page parapharmacie de vidal.fr liste, sous « Données administratives »,
chaque présentation du produit : libellé, statut (« Commercialisé »,
« Supprimé »…) et code EAN (ou « Code 13 », le code ACL à 13 chiffres, qui est
aussi un GTIN). Un statut n'est retenu pour une fiche que si son
code EAN figure tel quel sur une page : jamais par ressemblance de nom. Le nom
ne sert qu'à choisir quelles pages lire.
"""
import html
import re
import unicodedata
import urllib.parse

HOTE = 'www.vidal.fr'
RACINE = 'https://www.vidal.fr/'
PAGE_PRODUIT = re.compile(r'^https://www\.vidal\.fr/parapharmacie/[a-z0-9-]+-\d+\.html$')
DEBUT_PRESENTATIONS = 'Données administratives'
COMMERCIALISE = 'Commercialisé'
STATUTS = r'Commercialis[ée]|Supprim[ée]|Arr[êe]t[ée] de commercialisation|Non commercialis[ée]'
ENTETE = re.compile(r'\|\s*([^|]{6,200}?)\s*\|\s*(' + STATUTS + r')\s*\|')
CODE = re.compile(r'Code (?:EAN|13)\s*\|\s*(\d{8,14})')
MOTS_VIDES = {'de', 'la', 'le', 'les', 'du', 'des', 'et', 'a', 'en', 'pour', 'ml', 'g'}
TAILLE_SITEMAP = 32 * 1024 * 1024


def _texte(page):
    page = re.sub(r'<(script|style)\b.*?</\1>', '', page, flags=re.S | re.I)
    texte = html.unescape(re.sub(r'<[^>]+>', ' | ', page)).replace('\xa0', ' ')
    return re.sub(r'(\s*\|\s*)+', ' | ', texte)


def presentations(page):
    """[{libelle, statut, ean, codes}] d'une page VIDAL ; [] si la page n'en montre pas.

    Une présentation va de son en-tête (libellé | statut) au suivant ; tous ses
    codes (EAN, Code 13) sont gardés. Une présentation sans code est ignorée.
    """
    texte = _texte(page or '')
    debut = texte.find(DEBUT_PRESENTATIONS)
    if debut < 0:
        return []
    texte = texte[debut:]
    entetes = list(ENTETE.finditer(texte))
    trouvees = []
    for n, entete in enumerate(entetes):
        fin = entetes[n + 1].start() if n + 1 < len(entetes) else len(texte)
        codes = CODE.findall(texte, entete.end(), fin)
        if codes:
            trouvees.append({'libelle': entete.group(1).strip(' |'), 'statut': entete.group(2),
                             'ean': codes[-1], 'codes': codes})
    return trouvees


def gtin(code):
    """Forme comparable d'un code-barres : chiffres seuls, zéros de tête ôtés."""
    chiffres = re.sub(r'\D', '', str(code or ''))
    return chiffres.lstrip('0') or None


def mots(texte):
    texte = unicodedata.normalize('NFKD', str(texte)).encode('ascii', 'ignore').decode().lower()
    return [m for m in re.split(r'[^a-z0-9]+', texte) if m]


def mots_de_marque(marque):
    return [m for m in mots(marque) if m not in MOTS_VIDES and len(m) > 1]


def mots_de_page(url):
    """Mots de l'adresse d'une page produit, sans son numéro final."""
    segment = urllib.parse.urlsplit(url).path.rsplit('/', 1)[-1]
    return set(mots(segment.rsplit('-', 1)[0]))


def pages_de_marque(urls, marque):
    """Pages produit dont l'adresse contient tous les mots de la marque."""
    cles = mots_de_marque(marque)
    if not cles:
        return []
    return [u for u in urls if PAGE_PRODUIT.match(u) and set(cles) <= mots_de_page(u)]


def ordre_de_lecture(fiches_par_marque, pages_par_marque, limite):
    """Pages à lire, marques les plus rentables (fiches par page) d'abord, sans dépasser `limite`."""
    rentables = sorted((m for m, p in pages_par_marque.items() if p),
                       key=lambda m: fiches_par_marque.get(m, 0) / len(pages_par_marque[m]),
                       reverse=True)
    a_lire, vues = [], set()
    for marque in rentables:
        nouvelles = [u for u in pages_par_marque[marque] if u not in vues]
        if limite is not None and len(a_lire) + len(nouvelles) > limite:
            continue
        a_lire.extend(nouvelles)
        vues.update(nouvelles)
    return a_lire


def etablit(fiches, releves):
    """{ID produit: statut} pour les fiches dont le code EAN figure sur une page lue.

    `fiches` : [{'id', 'ean'}] ; `releves` : {url: presentations(page)}.
    Statut « commercialisé » si une présentation au même code l'est, sinon « arrêté ».
    """
    par_code = {}
    for url, liste in releves.items():
        for p in liste:
            for cle in {gtin(c) for c in p.get('codes') or [p['ean']]} - {None}:
                par_code.setdefault(cle, []).append(dict(p, page=url))
    statuts = {}
    for fiche in fiches:
        preuves = par_code.get(gtin(fiche.get('ean')))
        if not preuves:
            continue
        vendu = any(p['statut'].startswith(COMMERCIALISE) for p in preuves)
        statuts[fiche['id']] = {
            'statut': 'commercialisé' if vendu else 'arrêté',
            'preuves': preuves,
        }
    return statuts
