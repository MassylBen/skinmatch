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
import time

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

def _lis_jsonl(chemin):
    with open(chemin, encoding='utf-8') as fichier:
        return [json.loads(l) for l in fichier if l.strip()]


def _valeurs_a_reprendre(chemin, colonnes):
    """Cellules déjà remplies d'un classeur précédent, par feuille et par ID produit.

    C'est ce qui manquait au classeur v2 : les 30 codes-barres vérifiés du v1
    n'avaient pas été repris, parce que completer repartait du classeur de Momo.
    """
    valeurs = {}
    for feuille, colonne in colonnes.items():
        try:
            en_tete, lignes = catalogue.lis_feuille(chemin, feuille)
        except KeyError:
            continue
        par_id = {}
        for ligne in lignes:
            cle = ligne.get('ID produit')
            remplies = {numero: ligne.get(en_tete[numero - 1]) for numero in colonne.values()
                        if numero <= len(en_tete)}
            remplies = {n: v for n, v in remplies.items() if v not in (None, '')}
            if cle and remplies:
                par_id[cle] = remplies
        valeurs[feuille] = par_id
    return valeurs


def commande_completer(args):
    """Reporte dans le classeur de demandes : arbitrages tranchés, compositions
    relevées par le collecteur ET relues, et tout ce qu'un classeur précédent
    contenait déjà."""
    sources = [args.arbitrages, args.candidats, args.reprendre]
    if not any(sources):
        print('rien à reporter : passez --arbitrages, --candidats ou --reprendre',
              file=sys.stderr)
        return 2
    for chemin in sources:
        if chemin and not os.path.exists(chemin):
            print(f'fichier introuvable : {chemin}', file=sys.stderr)
            return 2

    compositions = {}
    if args.arbitrages:
        for d in _lis_jsonl(args.arbitrages):
            if d.get('choix') and d.get('composition'):
                compositions[d['id']] = (d['composition'], _source_lisible(d))
    nb_arbitrages = len(compositions)
    nb_collecte = 0
    if args.candidats:
        # Un candidat n'est reporté que si un humain l'a validé : la liste des
        # ID relus et acceptés est obligatoire.
        if not args.valides or not os.path.exists(args.valides):
            print('--candidats exige --valides : la liste des ID produit relus et '
                  'acceptés, un par ligne', file=sys.stderr)
            return 2
        with open(args.valides, encoding='utf-8') as fichier:
            valides = {l.split('#')[0].strip() for l in fichier} - {''}
        for c in _lis_jsonl(args.candidats):
            fiable = c.get('officielle') or c.get('source') == 'emballage'
            if c.get('id') in valides and fiable and c.get('composition'):
                if c['id'] not in compositions:
                    compositions[c['id']] = (c['composition'], _source_collecte(c))
                    nb_collecte += 1
        inconnus = valides - {c.get('id') for c in _lis_jsonl(args.candidats)}
        if inconnus:
            print(f'ID validés absents des candidats : {sorted(inconnus)[:5]}', file=sys.stderr)
            return 2

    colonnes = catalogue.COLONNES_A_REMPLIR['demandes_fournisseurs']
    reprises = _valeurs_a_reprendre(args.reprendre, colonnes) if args.reprendre else {}
    ecritures, places = {}, 0
    for feuille, colonne in colonnes.items():
        _, lignes = catalogue.lis_feuille(args.classeur, feuille)
        # lis_feuille saute les lignes vides : avec une ligne vide au milieu, le
        # numéro de ligne calculé ici désignerait la fiche d'en dessous.
        if catalogue.nombre_de_lignes(args.classeur, feuille) != len(lignes) + 1:
            print(f'« {feuille} » contient des lignes vides : report refusé, '
                  f'les numéros de ligne ne seraient pas sûrs', file=sys.stderr)
            return 2
        cellules = {}
        for numero, ligne in enumerate(lignes, start=2):
            cle = ligne.get('ID produit')
            for col, valeur in reprises.get(feuille, {}).get(cle, {}).items():
                cellules[(numero, col)] = valeur
            if 'composition' in colonne and cle in compositions:
                texte, source = compositions[cle]
                cellules.setdefault((numero, colonne['composition']), texte)
                if 'source' in colonne:
                    cellules.setdefault((numero, colonne['source']), source)
                places += 1
        ecritures[feuille] = cellules

    sortie = args.sortie or _sortie_par_defaut(args.classeur)
    ecrites, ignorees = catalogue.remplis(args.classeur, sortie, ecritures)
    conforme, ecarts = catalogue.verifie_integrite(args.classeur, sortie, colonnes)
    print(f'compositions : {nb_arbitrages} arbitrages, {nb_collecte} relevés validés ; '
          f'lignes concernées : {places}')
    if args.reprendre:
        print(f'reprises du classeur précédent : '
              f'{sum(len(v) for v in reprises.values())} lignes')
    print(f'écrites : {ecrites} ; déjà remplies, non touchées : {ignorees}')
    print(f'intégrité du classeur : {"conforme" if conforme else "ÉCARTS " + str(ecarts[:3])}')
    print(f'→ {sortie}')
    return 0 if conforme else 1


def _source_collecte(candidat):
    date = (candidat.get('releve_le') or '')[:10]
    reference = candidat.get('reference_formule')
    if candidat.get('source') == 'emballage':
        morceaux = [f"emballage photographié — {candidat.get('photo')}"]
    else:
        morceaux = [f"site officiel de la marque — {candidat['url']}"]
    if date:
        morceaux.append(f'relevé le {date}')
    if reference:
        morceaux.append(f'référence de formule {reference}')
    morceaux.append('robot catalogue, relu')
    return ' ; '.join(morceaux)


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
            lues.append(dict(recevables[0], titre=collecte.titre_de_page(page),
                             annonce_nouvelle_formule=collecte.annonce_nouvelle_formule(page)))
        if numero % 25 == 0:
            print(f'   {numero}/{len(retenues)} pages lues, '
                  f'{len(lues)} avec une liste INCI recevable', flush=True)

    attributions = collecte.attribue(lues, fiches, args.marque)
    releve_le = time.strftime('%Y-%m-%d')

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
                                             releve_le=releve_le,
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


# ── photos ───────────────────────────────────────────────────────────────────

COLONNES_PHOTOS = [
    ('Photo', 24), ('ID produit', 20), ('Code-barres', 15), ('Libellé', 40),
    ('Identification', 30), ('Recevable', 10), ('Refus', 40), ('Ingrédients', 10),
    ('Coquilles', 10), ('Mots à vérifier (lecture → nom proche)', 60),
    ('Composition lue', 90), ('Composition corrigée (relecture)', 90),
    ('Validé (oui / non)', 12), ('Texte lu sur la photo', 80),
]
TEXTE_BRUT_MAX = 3000


def commande_photos(args):
    """Photos d'emballage → classeur à relire. N'écrit rien au catalogue."""
    import openpyxl
    import photos
    tesseract, zbar = photos.outils()
    if not tesseract:
        print('tesseract introuvable : voir l\'en-tête de scripts/catalogue/photos.py',
              file=sys.stderr)
        return 2
    if not zbar:
        print('zbarimg absent : identification par le nom de fichier seulement',
              file=sys.stderr)
    cat = charge_catalogue(args.catalogue)
    _, lignes = catalogue.lis_feuille(args.demandes, 'Compositions manquantes')
    par_id = {str(l.get('ID produit')).upper(): l for l in lignes if l.get('ID produit')}
    par_code = {str(l.get('Code-barres')): l for l in lignes if l.get('Code-barres')}
    ecritures = photos.ecritures_attestees(cat.lignes, catalogue.COL_INCI)

    chemins = photos.photos_du_dossier(args.dossier)
    if not chemins:
        print(f'aucune photo dans {args.dossier}', file=sys.stderr)
        return 2
    classeur = openpyxl.Workbook()
    onglet = classeur.active
    onglet.title = 'Photos à relire'
    onglet.append([titre for titre, _ in COLONNES_PHOTOS])
    for numero, (_, largeur) in enumerate(COLONNES_PHOTOS, start=1):
        onglet.column_dimensions[openpyxl.utils.get_column_letter(numero)].width = largeur
    onglet.freeze_panes = 'C2'
    bilan = {'lues': 0, 'identifiees': 0, 'recevables': 0, 'sans_coquille': 0}
    with open(args.candidats, 'w', encoding='utf-8') as sortie:
        for chemin in chemins:
            lu = photos.lis_photo(chemin, par_id, par_code, cat.lexique, ecritures)
            bilan['lues'] += 1
            bilan['identifiees'] += bool(lu['id'])
            bilan['recevables'] += bool(lu['recevable'])
            bilan['sans_coquille'] += bool(lu['recevable'] and not lu['mesures']['coquilles'])
            onglet.append([
                lu['photo'], lu['id'], lu['code_barres'], lu['libelle'], lu['identification'],
                'oui' if lu['recevable'] else 'non', ' ; '.join(lu['refus']) or None,
                lu['mesures']['nb'], lu['mesures']['coquilles'],
                '\n'.join(lu['suggestions']) or None, lu['composition'] or None,
                None, None, (lu['texte_brut'] or '')[:TEXTE_BRUT_MAX],
            ])
            sortie.write(json.dumps({k: v for k, v in lu.items() if k != 'texte_brut'},
                                    ensure_ascii=False) + '\n')
    classeur.save(args.sortie)
    print(f"photos lues : {bilan['lues']} ; identifiées : {bilan['identifiees']} ; "
          f"liste recevable : {bilan['recevables']} (dont sans mot douteux : "
          f"{bilan['sans_coquille']})")
    print('rien n\'est écrit au catalogue : relire, corriger d\'après la photo, '
          'marquer « oui », puis lancer photos-relues')
    print(f'→ {args.sortie}')
    return 0


def commande_photos_relues(args):
    """Classeur de photos relu → candidats + liste des ID validés, pour completer.

    Seules passent les lignes marquées « oui », identifiées, dont la composition
    (corrigée si la colonne est remplie) est recevable et SANS mot douteux.
    """
    import collecte
    cat = charge_catalogue(args.catalogue)
    _, lignes = catalogue.lis_feuille(args.classeur, 'Photos à relire')
    retenues, refusees = [], []
    for ligne in lignes:
        if str(ligne.get('Validé (oui / non)') or '').strip().lower() != 'oui':
            continue
        texte = (ligne.get('Composition corrigée (relecture)')
                 or ligne.get('Composition lue') or '').strip()
        texte = inci.pour_ecriture(texte)
        recevable, refus, mesures = collecte.evalue(texte, cat.lexique)
        if not ligne.get('ID produit'):
            refusees.append((ligne.get('Photo'), 'produit non identifié'))
        elif not recevable:
            refusees.append((ligne.get('Photo'), '; '.join(refus)))
        elif mesures['coquilles']:
            refusees.append((ligne.get('Photo'), f"{mesures['coquilles']} mot(s) douteux : "
                                                 f"corriger la composition d'après la photo"))
        else:
            retenues.append({'id': ligne['ID produit'], 'composition': texte,
                             'photo': ligne.get('Photo'), 'source': 'emballage',
                             'releve_le': time.strftime('%Y-%m-%d')})
    with open(args.candidats_sortie, 'w', encoding='utf-8') as sortie:
        for r in retenues:
            sortie.write(json.dumps(r, ensure_ascii=False) + '\n')
    with open(args.valides_sortie, 'w', encoding='utf-8') as sortie:
        for r in retenues:
            sortie.write(f"{r['id']}  # photo {r['photo']}\n")
    print(f'validées et contrôlées : {len(retenues)} ; refusées : {len(refusees)}')
    for photo, motif in refusees[:20]:
        print(f'   {photo} : {motif}')
    print(f'→ {args.candidats_sortie} + {args.valides_sortie} (à passer à completer)')
    return 0 if not refusees else 1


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


# ── statuts-vidal ────────────────────────────────────────────────────────────

def commande_statuts_vidal(args):
    """Statut commercial des fiches sans composition, par leur code EAN sur vidal.fr."""
    import collecte
    import vidal

    _, lignes = catalogue.lis_feuille(args.demandes, 'Compositions manquantes')
    fiches = [{'id': l.get('ID produit'), 'ean': l.get('Code-barres'),
               'marque': str(l.get('Marque') or '').strip()}
              for l in lignes
              if l.get('ID produit') and vidal.gtin(l.get('Code-barres'))
              and not str(l.get('Composition INCI (à remplir)') or '').strip()]
    print(f'fiches sans composition avec un code-barres : {len(fiches)}')

    journal = collecte.Journal(args.journal)
    collecteur = collecte.Collecteur(cache=args.cache, journal=journal, delai=args.delai)
    collecteur.taille_max = vidal.TAILLE_SITEMAP
    urls = []
    for sitemap in collecteur.sitemaps(vidal.RACINE):
        urls.extend(collecteur.urls_du_sitemap(sitemap))
    urls = [u for u in urls if vidal.PAGE_PRODUIT.match(u)]
    print(f'pages parapharmacie au sitemap : {len(urls)}')

    nb_fiches = {}
    for f in fiches:
        nb_fiches[f['marque']] = nb_fiches.get(f['marque'], 0) + 1
    pages = {m: vidal.pages_de_marque(urls, m) for m in nb_fiches}
    a_lire = vidal.ordre_de_lecture(nb_fiches, pages, args.max_pages)
    retenues = set(a_lire)
    couvertes = sum(nb_fiches[m] for m, p in pages.items() if p and p[0] in retenues)
    print(f'marques présentes sur VIDAL : {sum(1 for p in pages.values() if p)} ; '
          f'pages retenues : {len(a_lire)} ; fiches de ces marques : {couvertes}')

    releves = {}
    for numero, url in enumerate(a_lire, start=1):
        releves[url] = vidal.presentations(collecteur.page(url) or '')
        if numero % 250 == 0:
            print(f'  {numero} pages lues', flush=True)
        if collecteur.hote_ferme(vidal.HOTE):
            print('vidal.fr a refusé l\'accès : arrêt', file=sys.stderr)
            break
    statuts = vidal.etablit(fiches, releves)
    releve_le = time.strftime('%Y-%m-%d')
    with open(args.sortie, 'w', encoding='utf-8') as sortie:
        for pid, s in statuts.items():
            sortie.write(json.dumps({'id': pid, 'releve_le': releve_le, **s},
                                    ensure_ascii=False) + '\n')
    vendus = sum(1 for s in statuts.values() if s['statut'] == 'commercialisé')
    print(f'statut établi par le code EAN : {len(statuts)} fiches '
          f'({vendus} commercialisées, {len(statuts) - vendus} arrêtées)')
    print('rien n\'est écrit au catalogue : aucune fiche n\'est marquée sans relecture')
    print(f'→ {args.sortie}')
    return 0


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
    completer.add_argument('--arbitrages', help='journal produit par arbitrer')
    completer.add_argument('--candidats', help='candidats.jsonl produit par explorer')
    completer.add_argument('--valides', help='ID produit relus et acceptés, un par ligne')
    completer.add_argument('--reprendre',
                           help='classeur déjà rempli dont on reprend les cellules')
    completer.add_argument('--sortie')
    completer.set_defaults(fonction=commande_completer)

    lecture = commandes.add_parser(
        'photos', help='lire des photos d\'emballage → classeur à relire')
    lecture.add_argument('dossier', help='dossier des photos')
    lecture.add_argument('--demandes', required=True,
                         help='classeur de demandes (onglet Compositions manquantes)')
    lecture.add_argument('--sortie', default='photos_a_relire.xlsx')
    lecture.add_argument('--candidats', default='photos_candidats.jsonl')
    lecture.set_defaults(fonction=commande_photos)

    relues = commandes.add_parser(
        'photos-relues', help='classeur de photos relu → entrées pour completer')
    relues.add_argument('classeur')
    relues.add_argument('--candidats-sortie', default='photos_relues.jsonl')
    relues.add_argument('--valides-sortie', default='photos_valides.txt')
    relues.set_defaults(fonction=commande_photos_relues)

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

    statuts = commandes.add_parser(
        'statuts-vidal', help='statut commercial des fiches par leur code EAN sur vidal.fr')
    statuts.add_argument('--demandes', required=True,
                         help='classeur de demandes (onglet Compositions manquantes)')
    statuts.add_argument('--sortie', default='statuts_vidal.jsonl')
    statuts.add_argument('--cache', default='.cache_pages')
    statuts.add_argument('--journal', default='vidal.jsonl')
    statuts.add_argument('--max-pages', type=int, default=3000)
    statuts.add_argument('--delai', type=float, default=2.0,
                         help='secondes entre deux requêtes')
    statuts.set_defaults(fonction=commande_statuts_vidal)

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
