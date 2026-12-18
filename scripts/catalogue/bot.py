#!/usr/bin/env python3
"""
Agent Catalogue — robot de complétion du catalogue SkinMatch

    python3 scripts/catalogue/bot.py arbitrer  compositions_a_trancher.xlsx
    python3 scripts/catalogue/bot.py completer demandes_fournisseurs.xlsx
    python3 scripts/catalogue/bot.py collecter --pages pages.json
    python3 scripts/catalogue/bot.py explorer  --marque NUXE --site https://www.nuxe.com --demandes ...
    python3 scripts/catalogue/bot.py demander  demandes_fournisseurs.xlsx
    python3 scripts/catalogue/bot.py verifier  source.xlsx rempli.xlsx
    python3 scripts/catalogue/bot.py tester

Toutes les commandes prennent `--catalogue` : le catalogue unifié sert de
référence (lexique INCI, préfixes de codes-barres, fiches déjà renseignées).

Principe de fonctionnement, à ne pas perdre de vue en modifiant ce fichier :
le robot n'écrit QUE dans les colonnes à remplir, ne remplace jamais une
cellule déjà renseignée, et laisse vide tout ce que les règles ne tranchent
pas. Une case vide coûte une demande à la marque ; une composition fausse
arrive devant une utilisatrice allergique (consigne n°1).
"""
import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import catalogue      # noqa: E402
import demandes       # noqa: E402
import inci           # noqa: E402
import verification   # noqa: E402

CATALOGUE_DEFAUT = 'SKIN_MATCH_CATALOGUE_UNIFIE.xlsx'
FEUILLE_ARBITRAGE = 'À trancher'
ETIQUETTES = ('A', 'B', 'C')


def charge_catalogue(chemin):
    if not chemin or not os.path.exists(chemin):
        print(f'catalogue introuvable : {chemin}', file=sys.stderr)
        print('sans lui, le lexique INCI est vide et le robot ne sait plus '
              'distinguer une coquille d\'un ingrédient : passez --catalogue',
              file=sys.stderr)
        sys.exit(2)
    cat = catalogue.Catalogue(chemin)
    print(f'catalogue : {len(cat.par_id)} fiches, '
          f'{len(cat.lexique)} clés INCI au lexique')
    return cat


# ── arbitrer ─────────────────────────────────────────────────────────────────

def commande_arbitrer(args):
    cat = charge_catalogue(args.catalogue)
    _, lignes = catalogue.lis_feuille(args.classeur, FEUILLE_ARBITRAGE)

    decisions, par_regle = [], {}
    for numero, ligne in enumerate(lignes, start=2):
        versions = {e: ligne.get(f'Version {e}') for e in ETIQUETTES}
        pages = {e: ligne.get(f'Page {e}') for e in ETIQUETTES}
        choix, regle, motif, details = verification.arbitre(versions, pages, cat.lexique)
        par_regle[regle] = par_regle.get(regle, 0) + 1
        decisions.append({
            'ligne': numero,
            'id': ligne.get('ID produit'),
            'marque': ligne.get('Marque'),
            'libelle': ligne.get('Libellé'),
            'choix': choix, 'regle': regle, 'motif': motif,
            'composition': inci.pour_ecriture(versions[choix]) if choix else None,
            'page': pages.get(choix) if choix else None,
            'groupes': details['groupes'],
        })

    colonne = catalogue.COLONNES_A_REMPLIR['compositions_a_trancher'][FEUILLE_ARBITRAGE]
    ecritures = {FEUILLE_ARBITRAGE: {
        (d['ligne'], colonne['choix']): d['choix']
        for d in decisions if d['choix']}}
    sortie = args.sortie or _sortie_par_defaut(args.classeur)
    ecrites, ignorees = catalogue.remplis(args.classeur, sortie, ecritures)

    conforme, ecarts = catalogue.verifie_integrite(
        args.classeur, sortie,
        catalogue.COLONNES_A_REMPLIR['compositions_a_trancher'])

    tranchees = sum(1 for d in decisions if d['choix'])
    print(f'lignes examinées : {len(decisions)}')
    print(f'par règle : {par_regle}')
    print(f'tranchées : {tranchees} ; laissées vides : {len(decisions) - tranchees}')
    print(f'écrites : {ecrites} ; déjà remplies, non touchées : {ignorees}')
    print(f'intégrité du classeur : {"conforme" if conforme else "ÉCARTS " + str(ecarts[:3])}')
    print(f'→ {sortie}')
    if args.journal:
        _ecris_journal(args.journal, decisions)
        print(f'→ {args.journal}')
    return 0 if conforme else 1


# ── completer ────────────────────────────────────────────────────────────────

def commande_completer(args):
    """Reporte les arbitrages tranchés dans le classeur de demandes."""
    if not args.arbitrages or not os.path.exists(args.arbitrages):
        print('passez --arbitrages, le journal produit par la commande arbitrer',
              file=sys.stderr)
        return 2
    with open(args.arbitrages, encoding='utf-8') as fichier:
        decisions = [json.loads(l) for l in fichier if l.strip()]
    retenues = {d['id']: d for d in decisions if d.get('choix') and d.get('composition')}

    colonnes = catalogue.COLONNES_A_REMPLIR['demandes_fournisseurs']
    ecritures, places = {}, 0
    for feuille, colonne in colonnes.items():
        if 'composition' not in colonne:
            continue
        _, lignes = catalogue.lis_feuille(args.classeur, feuille)
        cellules = {}
        for numero, ligne in enumerate(lignes, start=2):
            decision = retenues.get(ligne.get('ID produit'))
            if not decision:
                continue
            cellules[(numero, colonne['composition'])] = decision['composition']
            if 'source' in colonne:
                cellules[(numero, colonne['source'])] = _source_lisible(decision)
            places += 1
        ecritures[feuille] = cellules

    sortie = args.sortie or _sortie_par_defaut(args.classeur)
    ecrites, ignorees = catalogue.remplis(args.classeur, sortie, ecritures)
    conforme, ecarts = catalogue.verifie_integrite(args.classeur, sortie, colonnes)
    print(f'arbitrages tranchés : {len(retenues)} ; lignes concernées : {places}')
    print(f'écrites : {ecrites} ; déjà remplies, non touchées : {ignorees}')
    print(f'intégrité du classeur : {"conforme" if conforme else "ÉCARTS " + str(ecarts[:3])}')
    print(f'→ {sortie}')
    return 0 if conforme else 1


def _source_lisible(decision):
    page = decision.get('page') or ''
    domaine = verification.domaine(page) or 'source non renseignée'
    return f"{domaine} — arbitrage {decision['regle']} (robot catalogue)"


# ── collecter ────────────────────────────────────────────────────────────────

def commande_collecter(args):
    import collecte
    cat = charge_catalogue(args.catalogue)
    with open(args.pages, encoding='utf-8') as fichier:
        cibles = json.load(fichier)

    journal = collecte.Journal(args.journal)
    collecteur = collecte.Collecteur(cache=args.cache, journal=journal,
                                     delai=args.delai)
    retenus = ecartes = 0
    sortie = open(args.sortie, 'a', encoding='utf-8') if args.sortie else None
    try:
        for cible in cibles:
            page = collecteur.page(cible['url'])
            if page is None:
                ecartes += 1
                continue
            fiche = cat.par_id.get(cible.get('id'), {})
            libelle = fiche.get(catalogue.COL_LIBELLE) or fiche.get(catalogue.COL_NOM) or ''
            marque = cible.get('marque') or fiche.get(catalogue.COL_MARQUE) or ''
            bon, motif = collecte.correspond(cible.get('libelle', ''), libelle, marque)
            if not bon:
                journal.ecris('hors_sujet', url=cible['url'], id=cible.get('id'),
                              motif=motif)
                ecartes += 1
                continue
            trouves = collecte.candidats_de_page(page, cible['url'], cat.lexique)
            recevables = [c for c in trouves if c['recevable']]
            if not recevables:
                journal.ecris('sans_composition', url=cible['url'],
                              refus=[r for c in trouves for r in c['refus']][:3])
                ecartes += 1
                continue
            meilleur = recevables[0]
            meilleur.update({
                'id': cible.get('id'), 'marque': marque, 'libelle': libelle,
                'officielle': collecte.est_site_de_marque(meilleur['domaine'], marque),
                'rapprochement': motif,
            })
            journal.ecris('candidat', url=cible['url'], id=cible.get('id'),
                          officielle=meilleur['officielle'],
                          ingredients=meilleur['mesures']['nb'])
            if sortie:
                sortie.write(json.dumps(meilleur, ensure_ascii=False) + '\n')
            retenus += 1
    finally:
        if sortie:
            sortie.close()
    print(f'pages demandées : {len(cibles)}')
    print(f'candidats retenus : {retenus} ; écartés : {ecartes}')
    print('un candidat n\'est PAS une composition validée : il doit encore passer '
          'par arbitrer (deux sources concordantes) ou venir du site de la marque')
    if args.sortie:
        print(f'→ {args.sortie}')
    return 0


# ── explorer ─────────────────────────────────────────────────────────────────

COLONNES_REVUE = [
    ('ID produit', 22), ('Libellé catalogue', 44), ('Verdict', 12),
    ('Motif', 50), ('Titre de la page', 44), ('Page', 50),
    ('Source officielle', 10), ('Ingrédients', 8), ('Coquilles', 8),
    ('Vocabulaire reconnu', 10), ('Points à vérifier', 60),
    ('Référence de formule', 14), ('Composition proposée', 90),
]


def commande_explorer(args):
    """Toute une marque : sitemap → pages produit → liste INCI → fiche."""
    import collecte
    import openpyxl

    cat = charge_catalogue(args.catalogue)
    _, lignes = catalogue.lis_feuille(args.demandes, 'Compositions manquantes')
    cle = args.marque.strip().lower()
    fiches = [{'id': l.get('ID produit'), 'libelle': str(l.get('Libellé') or '')}
              for l in lignes
              if str(l.get('Marque') or '').strip().lower() == cle
              and not str(l.get('Composition INCI (à remplir)') or '').strip()]
    if not fiches:
        print(f'aucune fiche sans composition pour la marque « {args.marque} »',
              file=sys.stderr)
        return 2
    print(f'{args.marque} : {len(fiches)} fiches sans composition')

    os.makedirs(args.dossier, exist_ok=True)
    base = demandes.nom_de_fichier(args.marque)
    journal = collecte.Journal(os.path.join(args.dossier, f'{base}_journal.jsonl'))
    collecteur = collecte.Collecteur(cache=args.cache, journal=journal, delai=args.delai)

    urls = []
    for sitemap in collecte.pages_francaises(collecteur.sitemaps(args.site)):
        urls.extend(collecteur.urls_du_sitemap(sitemap))
    urls = collecte.pages_francaises(urls)
    retenues = collecte.preselectionne(urls, fiches, args.marque, args.max_pages)
    print(f'sitemap : {len(urls)} pages ; ressemblant à une fiche : {len(retenues)}')
    if not urls:
        print('sitemap vide ou inaccessible : voir le journal', file=sys.stderr)

    lues = []
    for numero, url in enumerate(retenues, start=1):
        page = collecteur.page(url)
        if page is None:
            continue
        candidats = collecte.candidats_de_page(page, url, cat.lexique)
        recevables = [c for c in candidats if c['recevable']]
        if recevables:
            lues.append(dict(recevables[0], titre=collecte.titre_de_page(page)))
        if numero % 25 == 0:
            print(f'   {numero}/{len(retenues)} pages lues, '
                  f'{len(lues)} avec une liste INCI recevable', flush=True)

    attributions = collecte.attribue(lues, fiches, args.marque)

    chemin_candidats = os.path.join(args.dossier, f'{base}_candidats.jsonl')
    chemin_revue = os.path.join(args.dossier, f'{base}_a_relire.xlsx')
    classeur = openpyxl.Workbook()
    onglet = classeur.active
    onglet.title = 'À relire'
    onglet.append([titre for titre, _ in COLONNES_REVUE])
    for numero, (_, largeur) in enumerate(COLONNES_REVUE, start=1):
        onglet.column_dimensions[openpyxl.utils.get_column_letter(numero)].width = largeur
    onglet.freeze_panes = 'C2'

    bilan = {}
    with open(chemin_candidats, 'w', encoding='utf-8') as sortie:
        for fiche in fiches:
            page, verdict, motif = attributions[fiche['id']]
            bilan[verdict] = bilan.get(verdict, 0) + 1
            officielle = bool(page) and collecte.est_site_de_marque(page['domaine'],
                                                                     args.marque)
            mesures = page['mesures'] if page else {}
            onglet.append([
                fiche['id'], fiche['libelle'], verdict, motif,
                page['titre'] if page else None, page['url'] if page else None,
                ('oui' if officielle else 'non') if page else None,
                mesures.get('nb'), mesures.get('coquilles'),
                round(mesures['reconnus'], 2) if page else None,
                ' ; '.join(collecte.points_a_verifier(page, fiche['libelle'])) or None
                if page else None,
                page.get('reference_formule') if page else None,
                page['composition'] if page else None,
            ])
            if page:
                sortie.write(json.dumps(dict(page, id=fiche['id'],
                                             libelle=fiche['libelle'],
                                             marque=args.marque,
                                             officielle=officielle,
                                             rapprochement=motif),
                                        ensure_ascii=False) + '\n')
    classeur.save(chemin_revue)

    print(f'pages avec une liste INCI recevable : {len(lues)}')
    print(f'fiches : {bilan}')
    print('rien n\'est écrit au catalogue : relire le classeur, puis reporter')
    print(f'→ {chemin_revue}')
    print(f'→ {chemin_candidats}')
    return 0


# ── demander ─────────────────────────────────────────────────────────────────

def commande_demander(args):
    cat = catalogue.Catalogue(args.catalogue) if os.path.exists(args.catalogue or '') else None
    _, lignes = catalogue.lis_feuille(args.classeur, 'Compositions manquantes')
    restantes = [l for l in lignes
                 if not str(l.get('Composition INCI (à remplir)') or '').strip()]
    recapitulatif = demandes.prepare(restantes, args.dossier, cat,
                                     nombre_de_marques=args.marques,
                                     minimum=args.minimum)
    couvertes = sum(r['references'] for r in recapitulatif)
    print(f'références sans composition : {len(restantes)}')
    print(f'dossiers préparés : {len(recapitulatif)} marques, '
          f'{couvertes} références ({couvertes / max(len(restantes), 1):.0%} du reste)')
    for entree in recapitulatif[:10]:
        print(f"   {entree['references']:4d}  {entree['marque']}")
    print(f'→ {args.dossier}')
    return 0


# ── verifier ─────────────────────────────────────────────────────────────────

def commande_verifier(args):
    jeu = args.colonnes or _devine_jeu_de_colonnes(args.source)
    colonnes = catalogue.COLONNES_A_REMPLIR.get(jeu, {})
    if not colonnes:
        print(f'jeu de colonnes inconnu : {jeu} '
              f'(attendu : {", ".join(catalogue.COLONNES_A_REMPLIR)})', file=sys.stderr)
        return 2
    conforme, ecarts = catalogue.verifie_integrite(args.source, args.rempli, colonnes)
    print(f'jeu de colonnes : {jeu}')
    if conforme:
        print('RÉSULTAT : conforme — aucune cellule hors périmètre modifiée')
        return 0
    print(f'RÉSULTAT : {len(ecarts)} écart(s) hors périmètre')
    for ecart in ecarts[:20]:
        print('   ', ecart)
    return 1


def _devine_jeu_de_colonnes(chemin):
    nom = os.path.basename(chemin).lower()
    for jeu in catalogue.COLONNES_A_REMPLIR:
        if jeu.replace('_', '') in nom.replace('_', '').replace('-', ''):
            return jeu
    return ''


# ── tester ───────────────────────────────────────────────────────────────────

def commande_tester(_args):
    import unittest
    dossier = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'tests')
    suite = unittest.defaultTestLoader.discover(dossier, top_level_dir=dossier)
    resultat = unittest.TextTestRunner(verbosity=2).run(suite)
    return 0 if resultat.wasSuccessful() else 1


# ── utilitaires ──────────────────────────────────────────────────────────────

def _sortie_par_defaut(chemin):
    racine, extension = os.path.splitext(chemin)
    return f'{racine}_REMPLI{extension}'


def _ecris_journal(chemin, decisions):
    os.makedirs(os.path.dirname(chemin) or '.', exist_ok=True)
    with open(chemin, 'w', encoding='utf-8') as fichier:
        for decision in decisions:
            fichier.write(json.dumps(decision, ensure_ascii=False) + '\n')


def construis_analyseur():
    analyseur = argparse.ArgumentParser(
        description='Robot de complétion du catalogue SkinMatch',
        epilog='Le robot propose, les règles disposent : rien ne s\'écrit sans règle.')
    analyseur.add_argument('--catalogue', default=CATALOGUE_DEFAUT,
                           help='catalogue unifié (référence : lexique, préfixes)')
    commandes = analyseur.add_subparsers(dest='commande', required=True)

    arbitrer = commandes.add_parser(
        'arbitrer', help='trancher entre plusieurs relevés d\'un même produit')
    arbitrer.add_argument('classeur')
    arbitrer.add_argument('--sortie')
    arbitrer.add_argument('--journal', default='arbitrages.jsonl',
                          help='une ligne JSON par décision, motif compris')
    arbitrer.set_defaults(fonction=commande_arbitrer)

    completer = commandes.add_parser(
        'completer', help='reporter les arbitrages dans le classeur de demandes')
    completer.add_argument('classeur')
    completer.add_argument('--arbitrages', default='arbitrages.jsonl')
    completer.add_argument('--sortie')
    completer.set_defaults(fonction=commande_completer)

    collecter = commandes.add_parser(
        'collecter', help='chercher les compositions sur les sites de marque')
    collecter.add_argument('--pages', required=True,
                           help='JSON : [{"id", "url", "libelle", "marque"}, ...]')
    collecter.add_argument('--sortie', default='candidats.jsonl')
    collecter.add_argument('--cache', default='.cache_pages')
    collecter.add_argument('--journal', default='collecte.jsonl')
    collecter.add_argument('--delai', type=float, default=2.0,
                           help='secondes entre deux requêtes sur un même hôte')
    collecter.set_defaults(fonction=commande_collecter)

    explorer = commandes.add_parser(
        'explorer', help='parcourir le site d\'une marque et proposer des compositions')
    explorer.add_argument('--marque', required=True,
                          help='nom exact de la marque dans le classeur de demandes')
    explorer.add_argument('--site', required=True, help='adresse du site de la marque')
    explorer.add_argument('--demandes', required=True,
                          help='classeur demandes_fournisseurs (le plus à jour)')
    explorer.add_argument('--dossier', default='collecte')
    explorer.add_argument('--cache', default='.cache_pages')
    explorer.add_argument('--max-pages', type=int, default=400)
    explorer.add_argument('--delai', type=float, default=2.0,
                          help='secondes entre deux requêtes sur un même hôte')
    explorer.set_defaults(fonction=commande_explorer)

    demander = commandes.add_parser(
        'demander', help='préparer les dossiers de demande aux marques')
    demander.add_argument('classeur')
    demander.add_argument('--dossier', default='demandes_marques')
    demander.add_argument('--marques', type=int, default=50,
                          help='nombre de marques, les plus lourdes d\'abord')
    demander.add_argument('--minimum', type=int, default=1,
                          help='références manquantes minimum pour écrire un dossier')
    demander.set_defaults(fonction=commande_demander)

    verifier = commandes.add_parser(
        'verifier', help='contrôler qu\'aucune colonne de Momo n\'a bougé')
    verifier.add_argument('source')
    verifier.add_argument('rempli')
    verifier.add_argument('--colonnes', help=', '.join(catalogue.COLONNES_A_REMPLIR))
    verifier.set_defaults(fonction=commande_verifier)

    tester = commandes.add_parser('tester', help='lancer les tests de non-régression')
    tester.set_defaults(fonction=commande_tester)
    return analyseur


def main(arguments=None):
    args = construis_analyseur().parse_args(arguments)
    return args.fonction(args)


if __name__ == '__main__':
    sys.exit(main())
