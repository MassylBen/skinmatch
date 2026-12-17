#!/usr/bin/env python3
"""
Agent Catalogue — Règles de décision

Le bot ne « choisit » jamais une composition : il applique des règles écrites,
et laisse vide dès qu'aucune ne s'applique. C'est la consigne n°1 — une erreur
de composition arrive devant une utilisatrice allergique ou enceinte, alors
qu'une case vide ne coûte qu'une demande à la marque.

Arbitrage entre plusieurs relevés d'un même produit :

  R0  Une version qui n'est pas une liste INCI (« liste indicative », « à
      vérifier sur l'emballage »), qui est triée par ordre alphabétique (ce
      n'est alors plus l'ordre officiel) ou trop courte, est écartée.
  R1  Une traduction française est écartée au profit d'une version INCI
      (consigne n°2). Les versions françaises ne servent jamais à comparer deux
      formules : les noms traduits ne s'apparient pas.
  R2  Si toutes les versions INCI décrivent la même formule, on garde la
      transcription la plus fidèle.
  R3  Si deux sources indépendantes concordent et qu'une troisième diverge, on
      retient la formule concordante — même critère que celui déjà retenu pour
      les codes-barres (« sûr = au moins deux sources concordantes »).
  R4  Sinon : vide, l'emballage ou la marque est nécessaire.

Garde-fou commun : si les versions retenues ne s'accordent pas sur l'ORDRE des
ingrédients, on laisse vide. L'ordre porte l'information de concentration, et
rien ne dit laquelle des deux sources l'a respecté.
"""
import itertools
import re
from urllib.parse import urlparse

import inci

# ── Seuils ────────────────────────────────────────────────────────────────────
# Calés sur les 333 arbitrages du lot de décembre 2026 : au-dessous, des
# formules réellement différentes passaient pour identiques.

JACCARD_MEME_FORMULE = 0.85   # part d'ingrédients communs
COUVERTURE_TRONQUEE = 0.90    # version incluse dans l'autre (liste tronquée)
ORDRE_TRONQUEE = 0.88
ORDRE_MINIMUM = 0.85          # garde-fou d'ordre sur le groupe retenu
PART_FRANCAIS_ECARTEE = 0.35
PART_ALPHABETIQUE_ECARTEE = 0.92
INGREDIENTS_MINIMUM = 3

REGLES = {
    'R1': "une seule version INCI exploitable (les autres sont des traductions "
          "françaises ou des listes indicatives)",
    'R2': "toutes les versions décrivent la même formule : la transcription la "
          "plus fidèle est retenue",
    'R3': "deux sources indépendantes concordent contre une divergente",
    'R4': "non tranché : l'emballage ou la marque reste nécessaire",
}


def domaine(url):
    hote = urlparse(str(url or '')).hostname or ''
    return hote.lower().removeprefix('www.') or None


# ── Variantes (consigne n°3) ──────────────────────────────────────────────────
# « Un autre format (30 ml / 50 ml) a souvent la même composition, mais une
# version teintée, enfant ou SPF différent n'a pas la même. »
#
# Le piège observé : le rapprochement par la composition ne distingue PAS les
# variantes de concentration, parce que Rétinol 0,2 %, 0,5 % et 1 % ont la même
# liste INCI. Trois produits se sont ainsi vu proposer le même code-barres.

MARQUEURS_VARIANTE = {
    'teinte': r'\b(teint\w*|tint\w*|nude|clair|medium|dor[ée]\w*|bronz\w*|beige|'
              r'sable|ivoire|shade|rose\b)',
    'teinte_num': r'(?<![\d.,])(?:0\d|[1-9]\d)(?![\d.,])(?!\s*(?:ml|l|g|kg|cl|%))',
    'enfant': r'\b(enfant\w*|kids?|b[ée]b[ée]|baby|junior|nourrisson)\b',
    'spf': r'\b(?:spf|ip)\s*(\d{1,2})\b',
    'dosage': r'\b(\d+(?:[.,]\d+)?)\s*%',
    'parfum': r'\b(sans\s+parfum|fragrance\s*free|non\s+parfum\w*)\b',
    'forme': r'\b(gel|cr[èe]me|baume|lait|huile|s[ée]rum|spray|stick|mousse|'
             r'brume|lotion|masque|fluide|l[ée]g[èe]re?|riche|eau)\b',
}
CONTENANCE = re.compile(
    r'\b\d+(?:[.,]\d+)?\s*(?:ml|l|g|kg|cl)\b|\b\d+\s*x\s*\d+\s*(?:ml|g)?\b|\bx\s*\d\b', re.I)


def variantes(libelle):
    """Marqueurs de variante présents dans un libellé."""
    texte = inci.sans_accents(libelle).lower()
    return {nom: frozenset(m.group(0).strip() for m in re.finditer(motif, texte))
            for nom, motif in MARQUEURS_VARIANTE.items()}


def _cle_sans_contenance(libelle, marque):
    texte = inci.sans_accents(libelle).lower()
    texte = CONTENANCE.sub(' ', texte)
    texte = re.sub(r'\b\d{2,4}\s*$', ' ', texte)
    for mot in inci.sans_accents(marque).lower().split():
        if len(mot) > 2:
            texte = texte.replace(mot, ' ')
    return re.sub(r'[^a-z0-9]+', ' ', texte).strip()


def transposable(libelle_a, marque_a, libelle_b, marque_b):
    """La composition de B peut-elle servir pour A ? (consigne n°3)

    Oui seulement si la marque et la dénomination sont les mêmes et que seule la
    contenance diffère. Rend (verdict, motif).
    """
    if inci.sans_accents(marque_a).lower().strip()[:4] != \
       inci.sans_accents(marque_b).lower().strip()[:4]:
        return False, 'marques différentes'
    if _cle_sans_contenance(libelle_a, marque_a) != _cle_sans_contenance(libelle_b, marque_b):
        return False, 'dénominations différentes une fois la contenance retirée'
    va, vb = variantes(libelle_a), variantes(libelle_b)
    divergents = [nom for nom in MARQUEURS_VARIANTE if va[nom] != vb[nom]]
    if divergents:
        return False, ('variante différente (' + ', '.join(divergents) +
                       ') : la consigne n°3 interdit la transposition')
    return True, 'mêmes marque et dénomination, seule la contenance diffère'


# ── Arbitrage entre relevés ───────────────────────────────────────────────────

def _meme_formule(a, b, mesures, qualites):
    mesure = mesures.get((a, b)) or mesures.get((b, a))
    if mesure is None:
        return False
    if mesure['jaccard'] >= JACCARD_MEME_FORMULE:
        return True
    petite = a if qualites[a]['nb'] <= qualites[b]['nb'] else b
    couverture = mesure['couverture_a'] if petite == a else mesure['couverture_b']
    return (couverture >= COUVERTURE_TRONQUEE
            and (mesure['ordre'] is None or mesure['ordre'] >= ORDRE_TRONQUEE))


def _rang(nom, qualites):
    """Ordre de préférence entre transcriptions du même produit.

    Les coquilles avérées passent avant tout : une version bourrée de fautes
    (« palmaticacid », « potassiumcethylphosphate », « Methypropanediol ») doit
    perdre face à une version propre, même plus courte. Un faux nom
    d'ingrédient ne se voit pas, et il met en défaut toute recherche
    d'allergène — alors qu'un code de formule égaré part au nettoyage.
    """
    q = qualites[nom]
    return (q['coquilles'], -round(q['reconnus'], 2), q['orphelins'],
            q['mojibake'], min(q['colles'], 3), q['en_tete'], q['legendes'],
            q['doublons'], round(q['francais'], 2), q['minuscules'], -q['nb'])


def _candidats(groupe, ecartees, francaises):
    """Versions du groupe qui peuvent être écrites dans le catalogue.

    Une traduction française ne l'est jamais : au pire le groupe n'a pas de
    candidat et la ligne reste vide.
    """
    utilisables = [n for n in groupe if n not in francaises]
    return [n for n in utilisables if n not in ecartees] or utilisables


def _ordre_coherent(groupe, mesures):
    for a, b in itertools.combinations(sorted(groupe), 2):
        mesure = mesures.get((a, b)) or mesures.get((b, a))
        if mesure and mesure['ordre'] is not None and mesure['ordre'] < ORDRE_MINIMUM:
            return False, (f"{a} et {b} donnent les mêmes ingrédients dans un ordre "
                           f"incompatible ({mesure['ordre']:.0%})")
    return True, None


def arbitre(versions, pages=None, lexique=None):
    """Choisit entre plusieurs relevés d'un même produit.

    `versions` : {étiquette: texte INCI}, par exemple {'A': ..., 'B': ..., 'C': ...}
    `pages`    : {étiquette: url}, pour juger de l'indépendance des sources.

    Rend (étiquette retenue ou None, code de règle, motif en clair, détails).
    """
    pages = pages or {}
    retenues = {k: v for k, v in versions.items() if isinstance(v, str) and v.strip()}
    details = {'nb_versions': len(retenues)}
    if len(retenues) < 2:
        return None, 'R4', 'moins de deux versions exploitables', details

    qualites = {}
    for nom, texte in retenues.items():
        autres = [t for k, t in retenues.items() if k != nom]
        qualites[nom] = inci.qualite(texte, lexique=lexique, autres_versions=autres)
    jeux = {nom: inci.jeux_de_noms(t) for nom, t in retenues.items()}

    mesures = {}
    for a, b in itertools.combinations(sorted(retenues), 2):
        jaccard, couv_a, couv_b, ordre = inci.ressemblance(jeux[a], jeux[b], lexique)
        mesures[(a, b)] = {'jaccard': jaccard, 'couverture_a': couv_a,
                           'couverture_b': couv_b, 'ordre': ordre}
    details['qualites'] = qualites
    details['mesures'] = mesures
    details['domaines'] = {k: domaine(v) for k, v in pages.items()}

    ecartees = {}
    for nom in retenues:
        motifs = []
        q = qualites[nom]
        if q['pas_une_liste']:
            motifs.append('liste signalée comme indicative ou non contractuelle')
        if q['alphabetique'] >= PART_ALPHABETIQUE_ECARTEE:
            motifs.append("liste triée par ordre alphabétique, donc pas l'ordre officiel")
        if q['nb'] < INGREDIENTS_MINIMUM:
            motifs.append('liste trop courte')
        if q['francais'] >= PART_FRANCAIS_ECARTEE:
            motifs.append('traduction française')
        if motifs:
            ecartees[nom] = motifs
    details['ecartees'] = ecartees

    francaises = {n for n in retenues
                  if qualites[n]['francais'] >= PART_FRANCAIS_ECARTEE}
    details['francaises'] = sorted(francaises)
    gardees = [n for n in sorted(retenues) if n not in ecartees]

    # Les groupes se construisent sur les seules versions INCI : des noms
    # traduits ne s'apparient pas, une traduction ferait un faux groupe à part.
    groupes = []
    for nom in (n for n in sorted(retenues) if n not in francaises):
        for groupe in groupes:
            if all(_meme_formule(nom, autre, mesures, qualites) for autre in groupe):
                groupe.append(nom)
                break
        else:
            groupes.append([nom])

    # Une traduction française peut en revanche CORROBORER un groupe quand elle
    # cite les noms INCI entre parenthèses : c'est une source indépendante de
    # plus. Elle n'est jamais retenue comme texte à écrire (consigne n°2).
    corroborations = {}
    for nom in sorted(francaises):
        for groupe in groupes:
            if groupe and all(_meme_formule(nom, autre, mesures, qualites)
                              for autre in groupe):
                corroborations[nom] = list(groupe)
                groupe.append(nom)
                break
    details['groupes'] = groupes
    details['corroborations'] = corroborations

    def conclut(choix, regle, motif, groupe):
        coherent, probleme = _ordre_coherent(groupe, mesures)
        if not coherent:
            return None, 'R4', (f'sources en désaccord sur l\'ordre des ingrédients '
                                f'({probleme}) → emballage ou marque requis'), details
        return choix, regle, motif, details

    if not groupes:
        return None, 'R4', 'aucune version INCI exploitable (toutes traduites)', details

    if len(groupes) == 1:
        candidats = _candidats(groupes[0], ecartees, francaises)
        if not candidats:
            return None, 'R4', 'aucune version INCI exploitable', details
        choix = min(candidats, key=lambda n: _rang(n, qualites))
        # Plusieurs relevés INCI concordants, ou un seul exploitable face à des
        # traductions : ce n'est pas la même règle, et Momo relit les motifs.
        regle = 'R2' if len(candidats) >= 2 else 'R1'
        motif = ['toutes les versions INCI décrivent la même formule'
                 if regle == 'R2' else 'une seule version INCI exploitable']
        motif += [f"{n} écartée ({', '.join(m)})" for n, m in ecartees.items()]
        if nom_corrobore := [n for n in groupes[0] if n in corroborations]:
            motif.append(f"formule corroborée par {', '.join(nom_corrobore)} "
                         f"(traduction française, non retenue à l'écriture)")
        motif.append(f"{choix} = transcription la plus fidèle "
                     f"({qualites[choix]['reconnus']:.0%} du vocabulaire INCI reconnu, "
                     f"{qualites[choix]['nb']} ingrédients, "
                     f"{qualites[choix]['coquilles']} coquille(s))")
        return conclut(choix, regle, ' ; '.join(motif), groupes[0])

    avec_gardees = [g for g in groupes if any(n in gardees for n in g)]
    if len(avec_gardees) == 1 and gardees:
        groupe = avec_gardees[0]
        choix = min((n for n in groupe if n in gardees), key=lambda n: _rang(n, qualites))
        motif = [f"{n} écartée ({', '.join(m)})" for n, m in ecartees.items()]
        motif.append(f'{choix} = seule version INCI exploitable')
        return conclut(choix, 'R1', ' ; '.join(motif), groupe)

    par_taille = sorted(groupes, key=len, reverse=True)
    majoritaire = par_taille[0]
    if len(majoritaire) >= 2 and len(par_taille[1]) < len(majoritaire):
        sources = {details['domaines'].get(n) for n in majoritaire}
        sources.discard(None)
        if len(sources) >= 2:
            candidats = _candidats(majoritaire, ecartees, francaises)
            if not candidats:
                return None, 'R4', 'aucune version INCI exploitable', details
            choix = min(candidats, key=lambda n: _rang(n, qualites))
            divergentes = [n for g in par_taille[1:] for n in g] + sorted(francaises)
            motif = [f"{len(majoritaire)} sources indépendantes donnent la même formule "
                     f"({', '.join(sorted(sources))})"]
            if divergentes:
                motif.append(f"version(s) divergente(s) : {', '.join(divergentes)}")
            motif.append(f'{choix} = meilleure transcription du groupe concordant')
            return conclut(choix, 'R3', ' ; '.join(motif), majoritaire)

    return None, 'R4', ('formules réellement différentes entre les sources, aucun arbitre '
                        '→ emballage ou marque requis'), details


# ── Codes-barres ──────────────────────────────────────────────────────────────

FIABILITE_SUFFISANTE = 'sûr'   # au moins deux sources concordantes, même format


def verdict_code_barres(candidats, fiabilite, verifs, blocages,
                        contradiction=None, corroboration=False):
    """Décide OUI / NON / vide pour un code-barres proposé.

    `contradiction` : motif prouvant que le code désigne un autre produit.
    `corroboration` : une fiche indépendante du catalogue porte ce code pour le
                      même produit et le même format.
    """
    if contradiction:
        return 'NON', contradiction
    if not candidats:
        return None, "aucun code n'a été retrouvé : rien à confirmer"
    if len(candidats) > 1:
        return None, (f"{len(candidats)} codes candidats, les sources ne concordent pas "
                      f"({', '.join(candidats)}) : à départager sur l'emballage")
    if blocages:
        return None, ' ; '.join(blocages)
    if str(fiabilite).strip() == FIABILITE_SUFFISANTE or corroboration:
        return 'OUI', ("fiabilité « sûr » (au moins deux sources concordantes) et tous les "
                       "contrôles possibles sans l'emballage sont au vert : "
                       + ' ; '.join(verifs))
    return None, (f"fiabilité « {fiabilite} » : une seule source sérieuse, ou un doute de "
                  f"format — la vérification sur l'emballage reste nécessaire "
                  f"(consigne n°4)")
