#!/usr/bin/env python3
"""
Agent Catalogue — tests de non-régression du moteur

Chaque test reprend un PIÈGE RÉEL rencontré sur le lot de 333 arbitrages de
décembre 2026. Ce ne sont pas des exemples inventés : ce sont les cas qui ont
fait choisir une mauvaise version avant correction. Les laisser passer, c'est
réécrire les mêmes erreurs.

    python3 scripts/catalogue/tests/test_moteur.py
"""
import json
import os
import shutil
import sys
import tempfile
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import bot                # noqa: E402
import catalogue          # noqa: E402
import collecte            # noqa: E402
import codes_barres as cb  # noqa: E402
import inci                # noqa: E402
import verification        # noqa: E402
import vidal               # noqa: E402


class TestNormalisation(unittest.TestCase):
    """Lecture et normalisation d'une liste INCI."""

    def test_mojibake(self):
        # Vu tel quel au catalogue : de l'UTF-8 relu en cp1252.
        self.assertEqual(inci.corrige_mojibake('Huile MinÃ©rale'), 'Huile Minérale')
        self.assertEqual(inci.corrige_mojibake('ParfumÂ\xa0bio'), 'Parfum\xa0bio')

    def test_noms_multiples(self):
        """« Water\\Aqua\\Eau » est UN ingrédient sous trois noms."""
        jeu = inci.noms(r'Water\Aqua\Eau')
        self.assertIn('water', jeu)
        self.assertIn('aqua', jeu)
        self.assertIn('eau', jeu)

    def test_nom_entre_parentheses(self):
        jeu = inci.noms('Mineral Oil (Paraffinum Liquidum/Huile minérale)')
        self.assertTrue({'mineraloil', 'paraffinumliquidum'} <= jeu)

    def test_renvoi_de_bas_de_page(self):
        """Un astérisque ou un (4) de renvoi ne change pas l'ingrédient."""
        self.assertEqual(inci.noms('Glycerin*') & inci.noms('Glycerin'),
                         inci.noms('Glycerin'))
        self.assertTrue(inci.noms('Aloe Barbadensis Leaf Juice (4)')
                        & inci.noms('Aloe Barbadensis Leaf Juice'))


class TestAppariement(unittest.TestCase):
    """Comparaison de deux relevés : même formule ou non ?"""

    def test_separateur_perdu(self):
        """Piège : une virgule avalée colle deux ingrédients en un seul.

        « Hydrogenated Coconut Oil/Jojoba Esters » d'un côté, deux ingrédients
        de l'autre : c'est la même formule, le jaccard doit valoir 1.
        """
        a = inci.jeux_de_noms('Aqua, Hydrogenated Coconut Oil/Jojoba Esters, Glycerin')
        b = inci.jeux_de_noms('Aqua, Hydrogenated Coconut Oil, Jojoba Esters, Glycerin')
        jaccard, _, _, _ = inci.ressemblance(a, b)
        self.assertEqual(jaccard, 1.0)

    def test_coquille_tolerée_pour_la_formule(self):
        """CARMEX : « cetyl esthers » et « Cetyl Esters », même formule."""
        a = inci.jeux_de_noms('Petrolatum, Lanolin, cetyl esthers, vanilin')
        b = inci.jeux_de_noms('Petrolatum, Lanolin, Cetyl Esters, Vanillin')
        jaccard, _, _, _ = inci.ressemblance(a, b)
        self.assertEqual(jaccard, 1.0)

    def test_ordre_mesure(self):
        a = inci.jeux_de_noms('Aqua, Glycerin, Parfum, Tocopherol, Citric Acid')
        b = inci.jeux_de_noms('Citric Acid, Tocopherol, Parfum, Glycerin, Aqua')
        _, _, _, ordre = inci.ressemblance(a, b)
        self.assertEqual(ordre, 0.0)


class TestQuasiHomonymes(unittest.TestCase):
    """`proche` : coquille de transcription, ou autre molécule ?"""

    COQUILLES = [
        ('cetylesthers', 'cetylesters'),
        ('vanilin', 'vanillin'),
        ('xylitylglucoside', 'xylityglucoside'),
        ('ethylhexylmethocinnamate', 'ethylhexylmethoxycinnamate'),
        ('limanthesalbaseedoil', 'limnanthesalbaseedoil'),
        ('palmaticacid', 'palmiticacid'),
        ('potassiumcethylphosphate', 'potassiumcetylphosphate'),
        ('dosiumhydroxide', 'sodiumhydroxide'),
        ('methypropanediol', 'methylpropanediol'),
    ]

    # Molécules RÉELLEMENT différentes : les confondre, c'est écrire un faux
    # ingrédient. Les préfixes chimiques (di-, tri-) et les chiffres comptent.
    DISTINCTES = [
        ('glyceryldioleate', 'glyceryloleate'),
        ('glyceryldioleate', 'glyceryllinoleate'),
        ('oleth10', 'oleth20'),
        ('ci77491', 'ci77891'),
        ('peg100stearate', 'peg40stearate'),
        ('c1215alkylbenzoate', 'c1216alkylbenzoate'),
        ('retinol', 'retinal'),
        ('zinc', 'zing'),
    ]

    def test_coquilles_reconnues(self):
        for a, b in self.COQUILLES:
            with self.subTest(paire=(a, b)):
                self.assertTrue(inci.proche(a, b), f'{a} ~ {b} devrait être une coquille')

    def test_molecules_distinctes(self):
        for a, b in self.DISTINCTES:
            with self.subTest(paire=(a, b)):
                self.assertFalse(inci.proche(a, b), f'{a} et {b} sont deux ingrédients')

    def test_lexique_protege_les_noms_attestes(self):
        """Deux noms au lexique sont deux ingrédients, jamais une coquille."""
        lexique = inci.Lexique({'tocopherol', 'tocopheryl'})
        self.assertFalse(inci.proche('tocopherol', 'tocopheryl', lexique))
        self.assertTrue(inci.proche('tocopherol', 'tocopherl'))


class TestLexique(unittest.TestCase):

    def setUp(self):
        self.lexique = inci.Lexique({'methylpropanediol', 'laminariadigitataextract',
                                     'aqua', 'glycerin', 'propanediol'})

    def test_coquille_identifiee(self):
        self.assertEqual(self.lexique.coquille(inci.noms('Methypropanediol')),
                         'methylpropanediol')

    def test_bruit_non_compte_comme_coquille(self):
        """« [ES500] » est un code de formule, pas un faux ingrédient."""
        self.assertIsNone(self.lexique.coquille(inci.noms('[ES500]')))

    def test_nom_connu_sans_coquille(self):
        self.assertIsNone(self.lexique.coquille(inci.noms('Glycerin')))


class TestFrancais(unittest.TestCase):
    """Consigne n°2 : préférer l'INCI à la traduction française."""

    INCI = ('Aqua, Glycerin, Cetearyl Alcohol, Butyrospermum Parkii Butter, '
            'Sodium Hydroxide, Parfum, Tocopherol, Citric Acid')
    FRANCAIS = ("Eau, Glycérine, Alcool cétéarylique, Beurre de karité, "
                "Hydroxyde de sodium, Parfum, Oxydes de fer, Acide citrique")

    def test_liste_inci_non_francaise(self):
        self.assertLess(inci.part_de_francais(self.INCI),
                        verification.PART_FRANCAIS_ECARTEE)

    def test_traduction_detectee(self):
        self.assertGreaterEqual(inci.part_de_francais(self.FRANCAIS),
                                verification.PART_FRANCAIS_ECARTEE)

    def test_accent_suffit(self):
        """La nomenclature INCI ne porte aucun accent."""
        self.assertTrue(inci.ingredient_en_francais('acide stéarique'))
        self.assertFalse(inci.ingredient_en_francais('Stearic Acid'))

    def test_preposition_suffit(self):
        self.assertTrue(inci.ingredient_en_francais('chlorure de sodium'))
        self.assertFalse(inci.ingredient_en_francais('Sodium Chloride'))


class TestTri(unittest.TestCase):
    """Une liste triée alphabétiquement a perdu l'information de concentration."""

    TRIEE = ('Aqua, Arginine, Ascorbyl Glucoside, Butyl Avocadate, '
             'C10-18 Triglycerides, Capryloyl Glycine, Cetearyl Alcohol, '
             'Citric Acid, Glycerin, Parfum, Tocopherol')

    def test_liste_triee_reperee(self):
        self.assertGreaterEqual(inci.part_alphabetique(self.TRIEE),
                                verification.PART_ALPHABETIQUE_ECARTEE)

    def test_liste_officielle_non_triee(self):
        officielle = ('Aqua, Glycerin, Cetearyl Alcohol, Butyrospermum Parkii Butter, '
                      'Tocopherol, Citric Acid, Arginine, Parfum, Sodium Hydroxide')
        self.assertLess(inci.part_alphabetique(officielle),
                        verification.PART_ALPHABETIQUE_ECARTEE)


class TestEcriture(unittest.TestCase):
    """Ce qui part au catalogue : on ne retire que ce qui n'est pas un ingrédient."""

    def test_peut_contenir_conserve(self):
        """La liste « peut contenir » fait partie de l'INCI : elle reste."""
        texte = ('Aqua, Glycerin, Mica, [+/- May Contain: CI 77891, CI 77491, '
                 'CI 77510]')
        sortie = inci.pour_ecriture(texte)
        self.assertIn('CI 77891', sortie)
        self.assertIn('CI 77510', sortie)

    def test_legende_bio_retiree(self):
        texte = ('Aqua, Glycerin, Aloe Barbadensis Leaf Juice*. '
                 '*Ingrédients issus de l\'agriculture biologique')
        sortie = inci.pour_ecriture(texte)
        self.assertNotIn('biologique', sortie.lower())
        self.assertIn('Aloe Barbadensis', sortie)

    def test_en_tete_retire(self):
        sortie = inci.pour_ecriture('Ingrédients : Aqua, Glycerin')
        self.assertTrue(sortie.lower().startswith('aqua'), sortie)

    def test_rien_perdu_sur_une_liste_propre(self):
        texte = 'Aqua, Glycerin, Parfum, Tocopherol, Citric Acid'
        self.assertEqual(len(inci.ingredients(inci.pour_ecriture(texte))),
                         len(inci.ingredients(texte)))


class TestArbitrage(unittest.TestCase):
    """Les règles R1 à R4, sur les cas qui les ont motivées."""

    LEXIQUE = inci.Lexique({
        'aqua', 'water', 'eau', 'glycerin', 'cetearylalcohol', 'parfum',
        'tocopherol', 'citricacid', 'sodiumhydroxide', 'palmiticacid',
        'potassiumcetylphosphate', 'petrolatum', 'lanolin', 'cetylesters',
        'ceraalba', 'theobromacacaoseedbutter', 'butyrospermumparkiibutter',
        'niacinamide', 'panthenol', 'squalane', 'propanediol', 'xanthangum',
    })
    PAGES = {'A': 'https://a-pharmacie.fr/p', 'B': 'https://b-pharmacie.com/p',
             'C': 'https://c-pharmacie.fr/p'}

    def arbitre(self, versions, pages=None):
        return verification.arbitre(versions, pages or self.PAGES, self.LEXIQUE)

    def test_R1_traduction_ecartee(self):
        """ISDIN : une version INCI, deux traductions françaises → l'INCI."""
        choix, regle, motif, _ = self.arbitre({
            'A': 'Aqua, Glycerin, Cetearyl Alcohol, Niacinamide, Panthenol, Parfum',
            'B': "Eau, Glycérine, Alcool cétéarylique, Niacinamide, Panthénol, Parfum",
        })
        self.assertEqual(choix, 'A')
        self.assertEqual(regle, 'R1')
        self.assertIn('française', motif)

    def test_R2_coquilles_perdent(self):
        """BIOTHERM : la version bourrée de fautes perd, même plus longue."""
        choix, regle, _, details = self.arbitre({
            'A': ('Aqua, Glycerin, palmaticacid, potassiumcethylphosphate, '
                  'Tocopherol, Citric Acid, Parfum'),
            'B': ('Aqua, Glycerin, Palmitic Acid, Potassium Cetyl Phosphate, '
                  'Tocopherol, Citric Acid, Parfum'),
        })
        self.assertEqual(choix, 'B')
        self.assertEqual(regle, 'R2')
        self.assertEqual(details['qualites']['B']['coquilles'], 0)
        self.assertGreater(details['qualites']['A']['coquilles'], 0)

    def test_R3_deux_sources_concordantes(self):
        """CARMEX : A et C concordent, B donne une autre formule."""
        commune = ('Petrolatum, Lanolin, Cera Alba, Cetyl Esters, '
                   'Theobroma Cacao Seed Butter, Tocopherol, Parfum')
        choix, regle, _, _ = self.arbitre({
            'A': commune.replace('Cetyl Esters', 'cetyl esthers').lower(),
            'B': 'Petrolatum, Lanolin, Squalane, Panthenol, Xanthan Gum, Aqua',
            'C': commune,
        })
        self.assertEqual(choix, 'C')
        self.assertEqual(regle, 'R3')

    def test_R3_refuse_si_meme_source(self):
        """Deux relevés du même site ne sont pas deux sources indépendantes."""
        commune = ('Petrolatum, Lanolin, Cera Alba, Cetyl Esters, '
                   'Theobroma Cacao Seed Butter, Tocopherol, Parfum')
        choix, regle, _, _ = self.arbitre(
            {'A': commune.lower(), 'B': 'Petrolatum, Squalane, Panthenol, Aqua, '
                                        'Xanthan Gum, Niacinamide', 'C': commune},
            {'A': 'https://meme-site.fr/1', 'B': 'https://autre.fr/2',
             'C': 'https://meme-site.fr/3'})
        self.assertIsNone(choix)
        self.assertEqual(regle, 'R4')

    def test_R4_formules_differentes(self):
        choix, regle, _, _ = self.arbitre({
            'A': 'Aqua, Glycerin, Niacinamide, Parfum, Tocopherol',
            'B': 'Petrolatum, Lanolin, Cera Alba, Squalane, Panthenol',
        })
        self.assertIsNone(choix)
        self.assertEqual(regle, 'R4')

    def test_liste_indicative_ecartee(self):
        """MEDICUBE : « liste indicative, vérifier sur l'emballage »."""
        _, _, _, details = self.arbitre({
            'A': ('Liste indicative, à vérifier sur l\'emballage : Aqua, '
                  'Glycerin, Niacinamide'),
            'B': 'Aqua, Glycerin, Niacinamide, Panthenol, Squalane, Parfum',
        })
        self.assertIn('A', details['ecartees'])

    def test_liste_triee_ecartee(self):
        """SEDACALM : la version triée alphabétiquement ne peut pas être retenue."""
        _, _, _, details = self.arbitre({
            'A': TestTri.TRIEE,
            'B': ('Aqua, Glycerin, Cetearyl Alcohol, Butyl Avocadate, '
                  'Capryloyl Glycine, Arginine, Ascorbyl Glucoside, '
                  'C10-18 Triglycerides, Citric Acid, Tocopherol, Parfum'),
        })
        self.assertIn('A', details['ecartees'])

    def test_garde_fou_ordre(self):
        """Mêmes ingrédients, ordre incompatible : on ne sait pas lequel suivre."""
        liste = ['Aqua', 'Glycerin', 'Cetearyl Alcohol', 'Niacinamide',
                 'Panthenol', 'Squalane', 'Propanedio', 'Tocopherol']
        choix, regle, motif, _ = self.arbitre({
            'A': ', '.join(liste),
            'B': ', '.join(reversed(liste)),
        })
        self.assertIsNone(choix)
        self.assertEqual(regle, 'R4')
        self.assertIn('ordre', motif)

    def test_traduction_jamais_retenue(self):
        """Une traduction peut corroborer, jamais être écrite (consigne n°2)."""
        choix, _, _, details = self.arbitre({
            'A': "Eau (Aqua), Glycérine (Glycerin), Niacinamide, Panthénol (Panthenol)",
            'B': 'Aqua, Glycerin, Niacinamide, Panthenol',
        })
        self.assertEqual(choix, 'B')
        self.assertIn('A', details['francaises'])

    def test_une_seule_version(self):
        choix, regle, _, _ = self.arbitre({'A': 'Aqua, Glycerin, Parfum'})
        self.assertIsNone(choix)
        self.assertEqual(regle, 'R4')


class TestTransposition(unittest.TestCase):
    """Consigne n°3 : une composition ne vaut que pour la même formule."""

    def test_contenance_differente_ok(self):
        ok, _ = verification.transposable('URIAGE BARIEDERM CR MAINS 50ML', 'Uriage',
                                          'URIAGE BARIEDERM CR MAINS 2X50ML', 'Uriage')
        self.assertTrue(ok)

    def test_teinte_differente_refusee(self):
        ok, motif = verification.transposable(
            'CLARINS FOND DE TEINT 30ML 00', 'Clarins',
            'CLARINS FOND DE TEINT 30ML 03', 'Clarins')
        self.assertFalse(ok)
        self.assertIn('variante', motif)

    def test_spf_different_refuse(self):
        ok, _ = verification.transposable('AVENE SOLAIRE SPF30 50ML', 'Avène',
                                          'AVENE SOLAIRE SPF50 50ML', 'Avène')
        self.assertFalse(ok)

    def test_version_enfant_refusee(self):
        ok, _ = verification.transposable('BIODERMA PHOTODERM KID SPF50 200ML', 'Bioderma',
                                          'BIODERMA PHOTODERM SPF50 200ML', 'Bioderma')
        self.assertFalse(ok)

    def test_concentration_differente_refusee(self):
        """Piège réel : Rétinol 0,2 / 0,5 / 1 % ont la MÊME liste INCI."""
        ok, _ = verification.transposable('THE ORDINARY RETINOL 0.2% 30ML', 'The Ordinary',
                                          'THE ORDINARY RETINOL 1% 30ML', 'The Ordinary')
        self.assertFalse(ok)

    def test_marques_differentes_refusees(self):
        ok, _ = verification.transposable('CREME MAINS 50ML', 'Uriage',
                                          'CREME MAINS 50ML', 'Avène')
        self.assertFalse(ok)


class TestCodesBarres(unittest.TestCase):
    """Consigne n°4 : un code se vérifie avant d'être dit sûr."""

    def test_cle_de_controle(self):
        self.assertTrue(cb.cle_valide('4005800381393'))
        self.assertFalse(cb.cle_valide('4005800381394'))

    def test_upc_vers_ean13(self):
        self.assertEqual(cb.en_ean13('012345678905'), '0012345678905')

    def test_code_magasin(self):
        """Préfixe 2xx : code interne de magasin, jamais un code fabricant."""
        self.assertTrue(cb.est_code_magasin('2001234567893'))
        self.assertFalse(cb.est_code_magasin('4005800381393'))

    def test_cellule_multi_codes(self):
        """Piège réel : plusieurs codes collés dans une seule cellule."""
        trouves = cb.codes('3337875597425; 3337875597432 / 3337875597449')
        self.assertEqual(len(trouves), 3)

    def test_prefixe_inconnu_bloque(self):
        from collections import Counter
        prefixes = {'uriage': Counter({'3661434': 120})}
        _, blocages = cb.controle('4005800381393', 'Uriage', prefixes)
        self.assertTrue(any('jamais vu' in b for b in blocages), blocages)

    def test_code_deja_attribue_bloque(self):
        _, blocages = cb.controle('4005800381393', proprietaires=[('PHA-1', 'Autre produit')])
        self.assertTrue(any('déjà porté' in b for b in blocages), blocages)


class TestEcritureClasseur(unittest.TestCase):
    """Renvoyer les fichiers sans toucher aux colonnes de Momo."""

    def setUp(self):
        import openpyxl
        self.dossier = tempfile.mkdtemp()
        self.source = os.path.join(self.dossier, 'source.xlsx')
        self.sortie = os.path.join(self.dossier, 'sortie.xlsx')
        classeur = openpyxl.Workbook()
        onglet = classeur.active
        onglet.title = 'Feuille'
        onglet.append(['ID produit', 'Marque', 'Composition', 'Source'])
        onglet.append(['PRD-1', 'Uriage', None, None])
        onglet.append(['PRD-2', 'Avène', 'Aqua, Glycerin', 'marque'])
        classeur.save(self.source)

    def tearDown(self):
        shutil.rmtree(self.dossier, ignore_errors=True)

    def test_cellule_vide_remplie(self):
        ecrites, ignorees = catalogue.remplis(
            self.source, self.sortie, {'Feuille': {(2, 3): 'Aqua, Parfum'}})
        self.assertEqual((ecrites, ignorees), (1, 0))

    def test_cellule_pleine_jamais_ecrasee(self):
        ecrites, ignorees = catalogue.remplis(
            self.source, self.sortie, {'Feuille': {(3, 3): 'autre chose'}})
        self.assertEqual((ecrites, ignorees), (0, 1))

    def test_integrite_hors_perimetre(self):
        import openpyxl
        catalogue.remplis(self.source, self.sortie, {'Feuille': {(2, 3): 'Aqua'}})
        colonnes = {'Feuille': {'composition': 3, 'source': 4}}
        conforme, ecarts = catalogue.verifie_integrite(self.source, self.sortie, colonnes)
        self.assertTrue(conforme, ecarts)

        classeur = openpyxl.load_workbook(self.sortie)
        classeur['Feuille'].cell(2, 2).value = 'Marque modifiée'
        classeur.save(self.sortie)
        conforme, ecarts = catalogue.verifie_integrite(self.source, self.sortie, colonnes)
        self.assertFalse(conforme)
        self.assertTrue(ecarts)


class TestCollecte(unittest.TestCase):
    """Extraction d'une liste INCI dans une page, et rapprochement produit."""

    LEXIQUE = inci.Lexique({
        'aqua', 'water', 'glycerin', 'cetearylalcohol', 'parfum', 'tocopherol',
        'citricacid', 'sodiumhydroxide', 'butyrospermumparkiibutter',
        'niacinamide', 'panthenol', 'squalane', 'propanediol', 'xanthangum',
        'caprylicaprictriglyceride', 'phenoxyethanol', 'tocopherylacetate',
    })

    PAGE = """<html><head><title>Crème</title>
      <script>var x = "Ingredients : poison, poison, poison";</script></head>
      <body>
        <h1>Crème hydratante 50 ml</h1>
        <div class="desc">Description : une crème riche qui nourrit la peau
          et respecte le film hydrolipidique.</div>
        <div class="benefices">Bénéfices : hydrate 24 h.</div>
        <section id="compo"><h2>Ingrédients</h2>
          <p>Aqua, Glycerin, Caprylic/Capric Triglyceride, Cetearyl Alcohol,
             Butyrospermum Parkii Butter, Niacinamide, Panthenol, Squalane,
             Xanthan Gum, Tocopherol, Phenoxyethanol, Parfum.</p>
        </section>
        <section><h2>Conseils d'utilisation</h2>
          <p>Appliquer matin et soir sur une peau propre.</p></section>
      </body></html>"""

    def test_extraction(self):
        candidats = collecte.candidats_de_page(self.PAGE, 'https://marque.fr/creme',
                                               self.LEXIQUE)
        recevables = [c for c in candidats if c['recevable']]
        self.assertTrue(recevables, candidats)
        composition = recevables[0]['composition']
        self.assertTrue(composition.lower().startswith('aqua'), composition)
        self.assertIn('Phenoxyethanol', composition)
        # Ni le script, ni le marketing, ni le mode d'emploi.
        self.assertNotIn('poison', composition.lower())
        self.assertNotIn('Appliquer', composition)
        self.assertNotIn('film hydrolipidique', composition)

    def test_marketing_refuse(self):
        page = ('<p>Composition : une formule concentree en actifs d origine '
                'naturelle, testee sous controle dermatologique, sans paraben '
                'ni silicone, pour une peau visiblement repulpee des les '
                'premiers jours d utilisation quotidienne.</p>')
        candidats = collecte.candidats_de_page(page, 'https://marque.fr/x', self.LEXIQUE)
        self.assertFalse([c for c in candidats if c['recevable']], candidats)

    def test_traduction_refusee(self):
        """Consigne n°2 : une liste traduite n'est pas une liste INCI."""
        page = ('<h2>Ingredients</h2><p>Eau, Glycérine, Alcool cétéarylique, '
                'Beurre de karité, Hydroxyde de sodium, Acide citrique, '
                'Oxydes de fer, Parfum, Huile de tournesol.</p>')
        candidats = collecte.candidats_de_page(page, 'https://marque.fr/x', self.LEXIQUE)
        self.assertFalse([c for c in candidats if c['recevable']])
        self.assertTrue(any('consigne n°2' in r for c in candidats for r in c['refus']),
                        candidats)

    def test_liste_triee_refusee(self):
        page = '<h2>Ingredients</h2><p>' + TestTri.TRIEE + '</p>'
        candidats = collecte.candidats_de_page(page, 'https://marque.fr/x', self.LEXIQUE)
        self.assertFalse([c for c in candidats if c['recevable']])

    def test_site_de_marque_reconnu(self):
        self.assertTrue(collecte.est_site_de_marque('uriage.com', 'Uriage'))
        self.assertTrue(collecte.est_site_de_marque('fr.caudalie.com', 'Caudalie'))
        self.assertFalse(collecte.est_site_de_marque('atida.fr', 'Uriage'))

    def test_rapprochement_abreviations(self):
        """Les libellés du catalogue sont abrégés, pas les titres de page."""
        bon, _ = collecte.correspond('Gel nettoyant purifiant 200 ml',
                                     'ZENIAC GEL NET PURIF HT 200ML1', 'Zeniac')
        self.assertTrue(bon)

    def test_rapprochement_variante_refuse(self):
        """Consigne n°3 : « Photoderm KID » n'est pas « Photoderm »."""
        bon, motif = collecte.correspond('Photoderm KID SPF50 200ml',
                                         'BIODERMA PHOTODERM SPF50 200ML', 'Bioderma')
        self.assertFalse(bon)
        self.assertIn('n°3', motif)

    def test_rapprochement_dosage_refuse(self):
        bon, _ = collecte.correspond('Retinol 1% 30ml',
                                     'THE ORDINARY RETINOL 0.2% 30ML', 'The Ordinary')
        self.assertFalse(bon)


class TestPolitesse(unittest.TestCase):
    """robots.txt, délai entre requêtes, cache : le robot ne harcèle personne."""

    ROBOTS_OUVERT = 'User-agent: *\nAllow: /'
    PAGE = '<h2>Ingredients</h2><p>Aqua, Glycerin, Parfum.</p>'

    def setUp(self):
        self.dossier = tempfile.mkdtemp()
        self.appels = []

    def tearDown(self):
        shutil.rmtree(self.dossier, ignore_errors=True)

    def _faux_site(self, robots=None):
        robots = self.ROBOTS_OUVERT if robots is None else robots

        def ouvre(url):
            self.appels.append(url)
            if url.endswith('/robots.txt'):
                return 200, robots
            return 200, self.PAGE
        return ouvre

    def _pages_demandees(self):
        return [u for u in self.appels if not u.endswith('robots.txt')]

    def test_robots_respecte(self):
        collecteur = collecte.Collecteur(
            ouvre=self._faux_site('User-agent: *\nDisallow: /produits/'), delai=0)
        self.assertIsNone(collecteur.page('https://marque.fr/produits/creme'))
        self.assertEqual(self._pages_demandees(), [])
        self.assertTrue(any(l['genre'] == 'ecartee' for l in collecteur.journal.lignes))

    def test_robots_autorise(self):
        collecteur = collecte.Collecteur(ouvre=self._faux_site(), delai=0)
        self.assertIsNotNone(collecteur.page('https://marque.fr/produits/creme'))

    def test_cache_evite_la_deuxieme_requete(self):
        collecteur = collecte.Collecteur(cache=self.dossier,
                                         ouvre=self._faux_site(), delai=0)
        collecteur.page('https://marque.fr/produits/creme')
        avant = len(self._pages_demandees())
        collecteur.page('https://marque.fr/produits/creme')
        self.assertEqual(len(self._pages_demandees()), avant)

    def test_delai_entre_requetes(self):
        collecteur = collecte.Collecteur(ouvre=self._faux_site(), delai=0.25)
        collecteur.page('https://marque.fr/a')
        depart = time.monotonic()
        collecteur.page('https://marque.fr/b')
        self.assertGreaterEqual(time.monotonic() - depart, 0.2)

    def test_hote_ferme_apres_refus(self):
        """403 : le site ne veut pas de robot, on arrête et on demandera la marque."""
        def refuse(url):
            self.appels.append(url)
            if url.endswith('/robots.txt'):
                return 200, self.ROBOTS_OUVERT
            return 403, ''
        collecteur = collecte.Collecteur(ouvre=refuse, delai=0)
        self.assertIsNone(collecteur.page('https://marque.fr/a'))
        self.assertIsNone(collecteur.page('https://marque.fr/b'))
        self.assertEqual(len(self._pages_demandees()), 1)
        self.assertTrue(any(l['genre'] == 'hote_ferme' for l in collecteur.journal.lignes))


class TestExploration(unittest.TestCase):
    """Découverte des pages d'une marque et attribution aux fiches."""

    ROBOTS = 'User-agent: *\nAllow: /\nSitemap: https://marque.fr/sitemap_index.xml'
    INDEX = ('<?xml version="1.0"?><sitemapindex>'
             '<sitemap><loc>https://marque.fr/sitemap_blog.xml</loc></sitemap>'
             '<sitemap><loc>https://marque.fr/sitemap_products.xml</loc></sitemap>'
             '</sitemapindex>')
    PRODUITS = ('<?xml version="1.0"?><urlset>'
                '<url><loc>https://marque.fr/fr/creme-fraiche-riche</loc></url>'
                '<url><loc>https://marque.fr/fr/creme-fraiche-fluide-matifiante</loc></url>'
                '<url><loc>https://marque.fr/fr/huile-prodigieuse</loc></url>'
                '<url><loc>https://marque.fr/en/prodigious-oil</loc></url>'
                '</urlset>')

    def _site(self, url):
        if url.endswith('/robots.txt'):
            return 200, self.ROBOTS
        if url.endswith('sitemap_index.xml'):
            return 200, self.INDEX
        if url.endswith('sitemap_products.xml'):
            return 200, self.PRODUITS
        if url.endswith('sitemap_blog.xml'):
            raise AssertionError('le sitemap du blog ne doit pas être lu')
        return 404, ''

    def test_sitemap_produits_prefere(self):
        collecteur = collecte.Collecteur(ouvre=self._site, delai=0)
        urls = []
        for sitemap in collecteur.sitemaps('https://marque.fr'):
            urls.extend(collecteur.urls_du_sitemap(sitemap))
        self.assertEqual(len(urls), 4)

    def test_pages_francaises(self):
        urls = collecte.pages_francaises(['https://marque.fr/fr/a', 'https://marque.fr/en/a',
                                          'https://fr.marque.com/b'])
        self.assertEqual(urls, ['https://marque.fr/fr/a', 'https://fr.marque.com/b'])

    def test_preselection(self):
        fiches = [{'id': '1', 'libelle': 'MARQUE HLE PRODIGIEUSE 100ML'}]
        retenues = collecte.preselectionne(
            ['https://marque.fr/fr/huile-prodigieuse', 'https://marque.fr/fr/magasins-paris',
             'https://marque.fr/fr/blog/routine-du-soir'], fiches, 'Marque')
        self.assertEqual(retenues, ['https://marque.fr/fr/huile-prodigieuse'])

    def test_titre(self):
        self.assertEqual(collecte.titre_de_page(
            '<title>X | Marque</title><h1 class="t">Crème<br> riche</h1>'), 'Crème riche')

    def test_attribution_ambigue_refusee(self):
        """« CREME FRAICHE 30ML » : riche, fluide ou légère ? On ne choisit pas."""
        pages = [{'url': 'u1', 'titre': 'Crème fraîche de beauté fluide matifiante',
                  'composition': 'Aqua, Squalane, Glycerin, Silica'},
                 {'url': 'u2', 'titre': 'Crème fraîche de beauté riche',
                  'composition': 'Aqua, Glycerin, Butyrospermum Parkii Butter, Squalane'},
                 {'url': 'u3', 'titre': 'Crème fraîche de beauté légère',
                  'composition': 'Aqua, Glycerin, Dicaprylyl Ether, Squalane'}]
        fiches = [{'id': 'precise', 'libelle': 'NUXE CR FRAICHE FLUIDE MATIFIANT 50ML'},
                  {'id': 'vague', 'libelle': 'NUXE CREME FRAICHE 30ML'}]
        resultat = collecte.attribue(pages, fiches, 'Nuxe')
        self.assertEqual(resultat['precise'][0]['url'], 'u1')
        self.assertIsNone(resultat['vague'][0])
        self.assertEqual(resultat['vague'][1], 'ambigu')

    def test_texture_differente_refusee(self):
        bon, motif = collecte.correspond('Crème fraîche de beauté riche',
                                         'NUXE CR FRAICHE FLUIDE 50ML', 'Nuxe')
        self.assertFalse(bon)
        self.assertTrue('texture' in motif or 'fluide' in motif, motif)

    def test_formats_partagent_la_page(self):
        """30 ml et 50 ml : même formule, même page (consigne n°3)."""
        pages = [{'url': 'u1', 'titre': 'Huile Prodigieuse'}]
        fiches = [{'id': 'a', 'libelle': 'NUXE HLE PRODIGIEUSE 50ML'},
                  {'id': 'b', 'libelle': 'NUXE HUILE PRODIGIEUSE 100ML'}]
        resultat = collecte.attribue(pages, fiches, 'Nuxe')
        self.assertEqual(resultat['a'][0]['url'], 'u1')
        self.assertEqual(resultat['b'][0]['url'], 'u1')


class TestGamme(unittest.TestCase):
    """Piège réel (simulation NUXE) : un nom de gamme couvre des dizaines de formules.

    La page « Baume Lèvres Rêve de Miel » s'attribuait à 16 fiches : crème mains,
    crème pieds, gel douche, crème visage… Sur un site de marque, qui vaut source
    officielle, chacune de ces attributions aurait écrit une fausse composition.
    """

    PAGE = 'Baume Lèvres Ultra-Nourrissant Rêve de Miel'

    def verdict(self, libelle):
        return collecte.correspond(self.PAGE, libelle, 'Nuxe')[0]

    def test_meme_produit_accepte(self):
        self.assertTrue(self.verdict('NUXE REVE MIEL BAUME LEVRES POT 15G X 12'))

    def test_autre_type_refuse(self):
        self.assertFalse(self.verdict('NUXE REVE MIEL CR MAIN TB75ML1'))
        self.assertFalse(self.verdict('NUXE REVE MIEL GEL DMQ FL200ML'))

    def test_autre_zone_refusee(self):
        self.assertFalse(self.verdict('NUXE REVE DE MIEL BAUME VISAGE TBE 30ML'))

    def test_autre_gamme_refusee(self):
        self.assertFalse(self.verdict('NUXE BAUM PRODIG LEV FL7ML'))
        self.assertFalse(self.verdict('NUXE BAUME LEV BEURRE ABRICOT TB 15ML'))

    def test_masque_de_la_gamme_refuse(self):
        self.assertFalse(collecte.correspond('Crème fraîche de beauté riche',
                                             'NUXE CR FRAI BEAUT MASQ TB50ML', 'Nuxe')[0])
        self.assertFalse(collecte.correspond('Crème fraîche de beauté riche',
                                             'NUXE SERUM CR FRAIC BEAUTE FL 30ML', 'Nuxe')[0])


class TestPageReelle(unittest.TestCase):
    """Piège réel (nuxe.com) : du marketing avant la liste, sous le même intitulé."""

    PAGE = ("<h2>Ingrédients</h2><p>Principaux actifs d'origine naturelle dont : "
            "7 huiles végétales précieuses: l'huile de Tsubaki hautement nourrissante "
            "et anti-âge, d'Amande douce adoucissante, de Camélia hydratante. "
            "Parfum mythique aux Notes de Fleur d'Oranger, Magnolia et Vanille. "
            "INGREDIENTS : COCO-CAPRYLATE/CAPRATE, MACADAMIA INTEGRIFOLIA SEED OIL, "
            "DICAPRYLYL ETHER, CAPRYLIC/CAPRIC TRIGLYCERIDE, TOCOPHEROL, "
            "PARFUM/FRAGRANCE, LIMONENE, LINALOOL.</p>")

    def test_marketing_retire(self):
        recevables = [c for c in collecte.candidats_de_page(self.PAGE, 'https://x.fr/p')
                      if c['recevable']]
        self.assertTrue(recevables)
        for candidat in recevables:
            self.assertTrue(candidat['composition'].startswith('COCO-CAPRYLATE'),
                            candidat['composition'][:80])

    def test_prose_refusee(self):
        texte = ("Aqua, Glycerin, une formule riche en huiles précieuses qui nourrit "
                 "intensément la peau dès la première application, Parfum, Tocopherol, "
                 "Citric Acid")
        recevable, refus, _ = collecte.evalue(texte)
        self.assertFalse(recevable)
        self.assertTrue(any('descriptif' in r for r in refus), refus)


class TestFinDeListe(unittest.TestCase):
    """Piège réel (nuxe.com) : le pied de page du site accolé à la composition."""

    def test_pied_de_page_coupe(self):
        page = ('<h2>Ingrédients</h2><p>AQUA, GLYCERIN, SQUALANE, CETEARYL ALCOHOL, '
                'TOCOPHEROL, PARFUM, CITRIC ACID.</p><ul><li>Anti rides &amp; anti âge global</li>'
                '<li>Newsletter Soyez les premiers informés</li>'
                '<li>J\'accepte la politique de protection des données</li></ul>')
        bloc = collecte.blocs_candidats(page)[0]
        self.assertTrue(bloc.endswith('CITRIC ACID.'), bloc)

    def test_liste_sur_plusieurs_lignes(self):
        page = ('<h2>Ingredients</h2><p>Aqua,<br>Glycerin,<br>Squalane,<br>'
                'Cetearyl Alcohol,<br>Tocopherol,<br>Parfum.</p><p>Livraison offerte</p>')
        bloc = collecte.blocs_candidats(page)[0]
        self.assertIn('Parfum', bloc)
        self.assertNotIn('Livraison', bloc)

    def test_peut_contenir_garde(self):
        page = ('<h2>Ingredients</h2><p>Aqua, Glycerin, Mica, Parfum, Tocopherol.</p>'
                '<p>[+/- MAY CONTAIN: CI 77891, CI 77491]</p><p>Avis clients</p>')
        bloc = collecte.blocs_candidats(page)[0]
        self.assertIn('CI 77491', bloc)
        self.assertNotIn('Avis', bloc)

    def test_nom_coupe_en_fin_de_ligne(self):
        # Piège réel (caudalie.com) : « CETYL » / « ALCOHOL » sur deux lignes ;
        # la liste était tronquée à neuf ingrédients.
        page = ('<h2>Ingrédients</h2><p>Liste complète d\'ingrédients : AQUA/WATER/EAU, '
                'GLYCERIN, COCO-CAPRYLATE/CAPRATE,<br>SORBITAN STEARATE, CETYL<br>'
                'ALCOHOL, SILICA, SQUALANE, TOCOPHEROL, CARBOMER, SODIUM PHYTATE, PAPAIN,'
                '<br>PARFUM (FRAGRANCE).(290/022)<br>Envie d\'en savoir plus sur un '
                'ingrédient ? Notre glossaire vous dit tout.</p>')
        bloc = collecte.blocs_candidats(page)[0]
        self.assertIn('CETYL ALCOHOL, SILICA', bloc)
        self.assertIn('PARFUM (FRAGRANCE)', bloc)
        self.assertNotIn('glossaire', bloc)

    def test_ligne_en_capitales_apres_un_point_non_accolee(self):
        page = ('<h2>Ingredients</h2><p>AQUA, GLYCERIN, SQUALANE, CETEARYL ALCOHOL, '
                'TOCOPHEROL, PARFUM.<br>LIVRAISON OFFERTE DES 49 EUROS</p>')
        bloc = collecte.blocs_candidats(page)[0]
        self.assertNotIn('LIVRAISON', bloc)


class TestAttributionsReelles(unittest.TestCase):
    """Les 7 attributions FAUSSES du premier passage réel sur nuxe.com.

    Chacune aurait écrit la composition d'un autre produit, depuis une source
    officielle — donc sans second avis. Aucune ne doit plus passer.
    """

    FAUSSES = [
        ('Baume Lèvres au miel', 'NUXE BAUM PRODIG LEV FL7ML'),
        ('Fluide Matifiant Hydratant 48h, Crème fraîche de beauté',
         'NUXE BIO BEAU CR HYD PS TB30ML'),
        ('Lait Corps Hydratant Apaisant 24H', 'NUXE LAIT CORPS HYD PECH/CARAM TB200ML'),
        ('Crème Liftante Regard', 'NUXE MERVEILLANCE LIFT GLOW CR LIFTAN50'),
        ('Shampooing Douche Après-Soleil', 'NUXE SUN APRES-SOLEIL 100ML'),
        ('Huile Délicate Démaquillante', 'NUXE HUILE MICEL DEMAQ 150ML'),
        ('Crème Concentrée de Nuit', 'NUXE CR PRODIGIEUSE NUIT POT 50ML'),
    ]
    JUSTES = [
        ('Crème corps nourrissante ultra-réconfortante 48h', 'NUXE CR CORP ULT RECONF 150ML'),
        ('Lait Démaquillant Onctueux', 'NUXE DUO LAIT DEMAQUILLANT 2X200ML'),
        ('Lotion tonique fraîcheur', 'NUXE DUO LOTION TONIQUE 2X200ML'),
    ]

    def test_fausses_refusees(self):
        for page, fiche in self.FAUSSES:
            with self.subTest(fiche=fiche):
                self.assertFalse(collecte.correspond(page, fiche, 'Nuxe')[0])

    def test_justes_acceptees(self):
        for page, fiche in self.JUSTES:
            with self.subTest(fiche=fiche):
                self.assertTrue(collecte.correspond(page, fiche, 'Nuxe')[0])

    def test_coffret_refuse(self):
        self.assertFalse(collecte.correspond('Rêve de Miel Gel Lavant Surgras',
                                             'NUXE REVE MIEL GEL SURG+CR CORPS 2X400',
                                             'Nuxe')[0])

    def test_ancienne_formule_refusee(self):
        page = {'url': 'u', 'titre': 'Crème corps nourrissante ultra-réconfortante 48h'}
        fiches = [{'id': 'ancienne', 'libelle': 'NUXE CR CORP ULT RECONF 150ML'},
                  {'id': 'nouvelle', 'libelle': 'NUXE CR CORPS ULTRA-RECONF NF 200ML'}]
        resultat = collecte.attribue([page], fiches, 'Nuxe')
        self.assertEqual(resultat['nouvelle'][1], 'attribuee')
        self.assertIsNone(resultat['ancienne'][0])

    def test_reference_de_formule_mise_a_part(self):
        page = ('<h2>Ingredients</h2><p>AQUA/WATER, GLYCERIN, SQUALANE, CETEARYL '
                'ALCOHOL, TOCOPHEROL, LIMONENE [N6403/A].</p>')
        candidat = collecte.candidats_de_page(page, 'https://x.fr/p')[0]
        self.assertNotIn('N6403', candidat['composition'])
        self.assertEqual(candidat['reference_formule'], 'N6403/A')

    def test_points_comme_separateurs(self):
        # Piège réel (clarins.fr) : la liste n'avait qu'un « ingrédient ».
        page = ('<h2>Ingrédients</h2><p>AQUA/WATER/EAU. GLYCERIN. BETAINE. CAPRYLIC/CAPRIC '
                'TRIGLYCERIDE. BUTYROSPERMUM PARKII (SHEA) BUTTER. CETEARYL ALCOHOL. '
                'SQUALANE. 1,2-HEXANEDIOL. TOCOPHEROL. MARIS SAL/SEA SALT/SEL MARIN. '
                '[V4189A]</p>')
        candidat = collecte.candidats_de_page(page, 'https://x.fr/p')[0]
        self.assertTrue(candidat['recevable'], candidat['refus'])
        self.assertEqual(candidat['mesures']['nb'], 10)
        self.assertIn('1,2-HEXANEDIOL', candidat['composition'])
        self.assertEqual(candidat['reference_formule'], 'V4189A')

    def test_point_final_seul_inchange(self):
        bloc = 'AQUA, GLYCERIN, SQUALANE, CETEARYL ALCOHOL, TOCOPHEROL. Parfum doux.'
        self.assertEqual(collecte._separateur_point(bloc), bloc)

    def test_reference_de_formule_entre_parentheses(self):
        page = ('<h2>Ingredients</h2><p>AQUA/WATER/EAU, GLYCERIN, SQUALANE, CETEARYL '
                'ALCOHOL, TOCOPHEROL, PARFUM (FRAGRANCE).(317/017)</p>')
        candidat = collecte.candidats_de_page(page, 'https://x.fr/p')[0]
        self.assertNotIn('317', candidat['composition'])
        self.assertTrue(candidat['composition'].rstrip('.').endswith('PARFUM (FRAGRANCE)'),
                        candidat['composition'])
        self.assertEqual(candidat['reference_formule'], '317/017')


class TestMarqueursAbreges(unittest.TestCase):
    """Relecture réelle (clarins.fr) : marqueurs d'une ou deux lettres ignorés."""

    CAS = [
        # (titre de page, adresse, libellé catalogue, attendu)
        ('Crème de Nuit Anti-Âge Revitalisante - Nutri Lumière',
         'https://www.clarins.fr/creme-anti-age-nutri-lumiere-nuit/C080033179.html',
         'CLARINS NUTR-LUM JR CR REVI LUM 50ML', False),
        ('Crème Premières Rides à la Niacinamide - Multi-Active',
         'https://www.clarins.fr/creme-hydratante-a-la-niacinamide---multi-active/CS00952495.html',
         'CLARINS MULTI-ACTIVE N CR 1ER RIDE PN50ML', False),
        ('Crème Premières Rides à la Niacinamide - Multi-Active',
         'https://www.clarins.fr/creme-hydratante-a-la-niacinamide---multi-active/CS00952495.html',
         'CLARINS MULTI-ACT J CR 1ER RIDES 50ML', True),
        ('Crème de Nuit à la Niacinamide - Premières Rides - Multi Active',
         'https://www.clarins.fr/creme-de-nuit-a-la-niacinamide---multi-active/CS00952611.html',
         'CLARINS MULTI-ACT NUIT CR 1ER RIDES 50ML', True),
        ('Crème de Nuit Anti-Âge [COLLAGEN]³ Technology - Extra-Firming',
         'https://www.clarins.fr/extra-firming-creme-de-nuit---toutes-peaux/CS01432014.html',
         'CLARINS EXTRA-FIRMING NUIT CR PS 50ML', False),
        ('Crème Nuit Peaux Très Sèches - Multi-Intensive',
         'https://www.clarins.fr/multi-intensive-nuit-peaux-tres-seches-creme-anti-age-50-ans/CS00595124.html',
         'CLARINS MULTI-INTENSIVE NUIT CR 50ML', False),
        ('BB Skin Detox Fluid SPF25',
         'https://www.clarins.fr/bb-skin-detox-fluid-spf-25/C050301034.html',
         'CLARINS BB SKIN DET FLUID SPF25 01L 45ML', False),
        ('BB Skin Detox Fluid SPF25',
         'https://www.clarins.fr/bb-skin-detox-fluid-spf-25/C050301034.html',
         'CLARINS BB SKIN DETOX FLU SPF25 00 F 45ML', False),
        ('Huile Orchidée Bleue - Peaux déshydratées',
         'https://www.clarins.fr/huile-orchidee-bleue---peaux-deshydratees/C010401002.html',
         'CLARINS HLE ORCHID BL PEAU DESHYDRAT 30', True),
        ('Baume Corps Super Hydratant au Beurre de Karité',
         'https://www.clarins.fr/baume-corps-hydratant-beurre-de-karite---peaux-seches/CS00243251.html',
         'CLARINS BAUME CORPS SUPER HYDRATANT 200', True),
    ]

    def test_cas_reels(self):
        for titre, url, libelle, attendu in self.CAS:
            with self.subTest(libelle=libelle):
                bon, motif, _ = collecte.evalue_correspondance(titre, libelle, 'CLARINS', url)
                self.assertEqual(bon, attendu, motif)

    def test_vrais_cas_de_la_seconde_relecture(self):
        cas = [
            # nom de gamme seulement dans l'adresse
            ("Masque Peeling à l'Acide Glycolique",
             'https://fr.caudalie.com/p/328/masque-peeling-glycolique-vinoperfect-328.html',
             'CAUDALIE VINOPERFECT MASQ PEEL TB50ML 1', 'CAUDALIE', True),
            # libellé sans zone (visage) contre une page « mains »
            ('Crème Mains Anti-Taches',
             'https://fr.caudalie.com/p/463/creme-mains-anti-taches-vinoperfect-463.html',
             'CAUDALIE VINOPERFECT CR JR EC A-TAC 50ML', 'CAUDALIE', False),
            ('Crème Mains Anti-Taches',
             'https://fr.caudalie.com/p/463/creme-mains-anti-taches-vinoperfect-463.html',
             'CAUDALIE VINOPERFECT CREME MAINS 50ML', 'CAUDALIE', True),
            # même nom, la zone en plus
            ('Baume-Huile Hydratant "Tonic" - Corps',
             'https://www.clarins.fr/baume-huile-tonic-/CS00566172.html',
             'CLARINS BAUME-HLE HYDRATANT "TONIC" 200', 'CLARINS', True),
            # « SPF50+ » n'est pas un coffret
            ('Eau Solaire Très Haute Protection SPF50+',
             'https://fr.caudalie.com/p/537R1/eau-solaire-tres-haute-protection-spf-50-537r1.html',
             'CAUDALIE EAU SOLAIRE SPF50+ 75ML', 'CAUDALIE', True),
            # « bronzant » / « bronzante »
            ('Gelée Fraîche Auto-Bronzante Express Visage & Corps',
             'https://www.clarins.fr/gelee-fraiche-auto-bronzante-express-visage--amp%3B-corps/CS01706076.html',
             'CLARINS GELEE AUTO-BRONZANT EXPRESS 125', 'CLARINS', True),
            # « NT » = nuit
            ('Duo Crème Nuit Glycolique Anti-Taches & sa recharge',
             'https://fr.caudalie.com/p/vir-462-465/duo-creme-nuit-glycolique-anti-taches-vinoperfect-x.html',
             'CAUDALIE VINOPERFECT CR JR PP TB40ML', 'CAUDALIE', False),
        ]
        for titre, url, libelle, marque, attendu in cas:
            with self.subTest(libelle=libelle):
                bon, motif, _ = collecte.evalue_correspondance(titre, libelle, marque, url)
                self.assertEqual(bon, attendu, motif)

    def test_coffret_toujours_refuse(self):
        self.assertFalse(collecte.correspond('Rêve de Miel Gel Lavant Surgras',
                                             'NUXE REVE MIEL GEL SURG+CR CORPS 2X400', 'Nuxe')[0])

    def test_liste_dans_les_donnees_structurees(self):
        # Piège réel (caudalie.com, Resveratrol-Lift) : la liste n'est pas affichée.
        page = ('<html><head><script type="application/ld+json">{"@type":"Product",'
                '"name":"Sérum","additionalProperty":[{"@type":"PropertyValue",'
                '"name":"Liste complète d\'ingrédients","value":"AQUA/WATER/EAU, BUTYLENE '
                'GLYCOL, GLYCERIN, SQUALANE, TOCOPHERYL ACETATE, SODIUM HYALURONATE, '
                'TRIPEPTIDE-1."}]}</script></head><body><h1>Sérum</h1></body></html>')
        candidat = collecte.candidats_de_page(page, 'https://x.fr/p')[0]
        self.assertTrue(candidat['recevable'], candidat['refus'])
        self.assertTrue(candidat['composition'].startswith('AQUA/WATER/EAU'))

    def test_nouvelle_formule_annoncee_signalee(self):
        page = {'titre': 'Crème', 'url': 'https://x.fr/p', 'mesures': {'coquilles': 0},
                'annonce_nouvelle_formule': True}
        self.assertTrue(any('nouvelle formule' in p
                            for p in collecte.points_a_verifier(page, 'CREME')))

    def test_abreviations_seulement_cote_fiche(self):
        self.assertFalse(collecte._de_nuit("N°1 de J'adore", cote_fiche=False))
        self.assertEqual(collecte.types_de_peau('Crème PS'), set())
        self.assertEqual(collecte.types_de_peau('CR PS', cote_fiche=True), {'seche'})

    def test_tres_seche_distincte_de_seche(self):
        self.assertEqual(collecte.types_de_peau('Peaux très sèches'), {'tres_seche'})

    def test_teinte_hors_maquillage_ignoree(self):
        self.assertIsNone(collecte.teinte_de_maquillage('CLARINS BRIGHT PLUS SERUM 30'))
        self.assertEqual(collecte.teinte_de_maquillage('BB SKIN SPF25 02M 45ML'), '02m')

    def test_relance_signalee(self):
        page = {'titre': 'Crème Premières Rides à la Niacinamide - Multi-Active',
                'url': 'https://www.clarins.fr/creme-hydratante-a-la-niacinamide---multi-active/X.html',
                'mesures': {'coquilles': 0}}
        points = collecte.points_a_verifier(page, 'CLARINS MULTI-ACT J CR 1ER RIDES 50ML')
        self.assertTrue(any('niacinamide' in p for p in points), points)

    def test_actif_du_libelle_non_signale(self):
        page = {'titre': "Masque Peeling à l'Acide Glycolique", 'url': 'https://x.fr/p',
                'mesures': {'coquilles': 0}}
        self.assertEqual(collecte.points_a_verifier(page, 'CAUDALIE MASQ PEEL GLY TB75ML1'), [])

    def test_coquilles_du_site_signalees(self):
        page = {'titre': 'Crème Exfoliante', 'url': 'https://x.fr/p', 'mesures': {'coquilles': 2}}
        self.assertTrue(collecte.points_a_verifier(page, 'CR EXFOL')[0].startswith('2 coquille'))

    def test_codes_de_formule_clarins(self):
        for code in ('V3237B1', '01M2827-00', '01S4492'):
            with self.subTest(code=code):
                page = ('<h2>Ingredients</h2><p>AQUA/WATER/EAU, GLYCERIN, SQUALANE, '
                        f'CETEARYL ALCOHOL, TOCOPHEROL, CI 42090/BLUE 1 [{code}].</p>')
                candidat = collecte.candidats_de_page(page, 'https://x.fr/p')[0]
                self.assertNotIn(code, candidat['composition'])
                self.assertEqual(candidat['reference_formule'], code)


class TestCompleter(unittest.TestCase):
    """Report dans le classeur de demandes : rien sans validation humaine, rien de perdu."""

    def setUp(self):
        import argparse
        import openpyxl
        self.argparse = argparse
        self.dossier = tempfile.mkdtemp()
        self.source = os.path.join(self.dossier, 'demandes.xlsx')
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = 'Compositions manquantes'
        ws.append(['Marque', 'ID produit', 'Code-barres', 'Libellé', 'Catégorie', 'Pays',
                   'Composition INCI (à remplir)', 'Source'])
        ws.append(['NUXE', 'PHA-1', '1', 'NUXE LAIT', 'x', 'France', None, None])
        ws.append(['NUXE', 'PHA-2', '2', 'NUXE EAU', 'x', 'France', None, None])
        ws2 = wb.create_sheet('Plus commercialisés')
        ws2.append(['Marque', 'ID produit', 'Code-barres', 'Libellé', 'Statut', 'Composition'])
        ws2.append(['NUXE', 'PHA-9', '9', 'NUXE OLD', 'arrêté', None])
        ws3 = wb.create_sheet('Codes-barres à fournir')
        ws3.append(['ID produit', 'Marque', 'Produit', 'Proposé', 'Raison', 'Vérifié'])
        ws3.append(['PRD-1', 'X', 'Y', None, None, None])
        wb.save(self.source)
        self.candidats = os.path.join(self.dossier, 'c.jsonl')
        with open(self.candidats, 'w', encoding='utf-8') as f:
            for i in ('PHA-1', 'PHA-2'):
                f.write(json.dumps({'id': i, 'officielle': True, 'url': 'https://www.nuxe.com/p',
                                    'composition': 'AQUA, GLYCERIN', 'releve_le': '2026-12-18'}) + '\n')
        self.valides = os.path.join(self.dossier, 'v.txt')
        with open(self.valides, 'w', encoding='utf-8') as f:
            f.write('PHA-1  # relu\n')

    def args(self, **k):
        base = dict(classeur=self.source, arbitrages=None, candidats=None, valides=None,
                    reprendre=None, sortie=os.path.join(self.dossier, 'sortie.xlsx'))
        base.update(k)
        return self.argparse.Namespace(**base)

    def test_seuls_les_candidats_valides_sont_reportes(self):
        self.assertEqual(bot.commande_completer(self.args(candidats=self.candidats,
                                                          valides=self.valides)), 0)
        _, lignes = catalogue.lis_feuille(os.path.join(self.dossier, 'sortie.xlsx'),
                                          'Compositions manquantes')
        self.assertEqual(lignes[0]['Composition INCI (à remplir)'], 'AQUA, GLYCERIN')
        self.assertIn('site officiel', lignes[0]['Source'])
        self.assertIsNone(lignes[1]['Composition INCI (à remplir)'])

    def test_candidats_sans_liste_de_validation_refuses(self):
        self.assertEqual(bot.commande_completer(self.args(candidats=self.candidats)), 2)

    def test_reprise_conserve_les_codes_barres(self):
        # Défaut réel du classeur v2 : les codes-barres vérifiés du v1 perdus.
        import openpyxl
        ancien = os.path.join(self.dossier, 'ancien.xlsx')
        wb = openpyxl.load_workbook(self.source)
        wb['Codes-barres à fournir'].cell(2, 6).value = '3264680000000'
        wb.save(ancien)
        self.assertEqual(bot.commande_completer(self.args(reprendre=ancien)), 0)
        _, lignes = catalogue.lis_feuille(os.path.join(self.dossier, 'sortie.xlsx'),
                                          'Codes-barres à fournir')
        self.assertEqual(lignes[0]['Vérifié'], '3264680000000')

    def test_ligne_vide_au_milieu_refusee(self):
        import openpyxl
        wb = openpyxl.load_workbook(self.source)
        ws = wb['Compositions manquantes']
        ws.insert_rows(3)
        wb.save(self.source)
        self.assertEqual(bot.commande_completer(self.args(candidats=self.candidats,
                                                          valides=self.valides)), 2)


class TestPhotos(unittest.TestCase):
    """Lecture d'emballage : textes réellement rendus par la lecture automatique."""

    def setUp(self):
        import photos
        self.photos = photos

    def test_ligne_vide_au_milieu_de_la_liste(self):
        # Rendu réel de tesseract : la liste était coupée à « GLYCERYL ».
        texte = ('Crème hydratante - peaux sèches\n\nINGREDIENTS: AQUA / WATER, GLYCERIN, '
                 'KAOLIN, SODIUM COCOYL ISETHIONATE, GLYCERYL\n\nSTEARATE SE, CETYL ALCOHOL, '
                 'NIACINAMIDE, CARRAGEENAN, BETA-\nGLUCAN, CERAMIDE NP, XANTHAN\nGUM, BENZOIC '
                 'ACID\n\nFabriqué en France - Lot 2408B\nPAO 12M 50mle\n')
        liste = self.photos.liste_inci(texte)
        self.assertIn('GLYCERYL STEARATE SE', liste)
        self.assertIn('BETAGLUCAN', liste.replace('-', ''))
        self.assertTrue(liste.endswith('BENZOIC ACID'), liste)
        self.assertNotIn('Lot', liste)

    def test_virgule_avant_la_ligne_vide(self):
        texte = ('INGREDIENTS: AQUA, GLYCERIN, CAPRYLYL\nGLYCOL, HECTORITE,\n\n'
                 'PHYTOSPHINGOSINE, BENZOIC ACID\n\nFabriqué en France\n')
        self.assertTrue(self.photos.liste_inci(texte).endswith('PHYTOSPHINGOSINE, BENZOIC ACID'))

    def test_point_final_puis_texte(self):
        texte = ('Ingredients: Aqua, Glycerin, Squalane, Cetearyl Alcohol, Tocopherol.\n\n'
                 'Une crème fondante qui hydrate 24h\n')
        self.assertTrue(self.photos.liste_inci(texte).endswith('Tocopherol.'))

    def test_identification_par_nom_de_fichier(self):
        fiche = {'ID produit': 'PHA-3264680005930', 'Code-barres': '3264680005930'}
        par_id, par_code = {'PHA-3264680005930': fiche}, {'3264680005930': fiche}
        for nom in ('3264680005930.jpg', '3264680005930_2.jpg', 'PHA-3264680005930.png'):
            with self.subTest(nom=nom):
                self.assertIs(self.photos.identifie(nom, par_id, par_code)[0], fiche)
        self.assertIsNone(self.photos.identifie('IMG_0043.jpg', par_id, par_code)[0])

    def test_suggestion_sans_correction(self):
        lexique = inci.Lexique({'glycerin', 'aqua', 'methylpropanediol', 'water'})
        sortie = self.photos.suggestions('AQUA, METHYPROPANEDIOL', lexique,
                                         {'methylpropanediol': 'Methylpropanediol'})
        self.assertEqual(sortie, ['METHYPROPANEDIOL → Methylpropanediol ?'])


class TestFormatsMultiples(unittest.TestCase):

    def test_egalite_sans_consequence(self):
        """Deux pages ex aequo, même composition : c'est un seul produit."""
        compo = 'Aqua, Glycerin, Poloxamer 184, Rosa Damascena Flower Water, Parfum'
        pages = [{'url': 'u30', 'titre': 'Eau micellaire démaquillante 30ml', 'composition': compo},
                 {'url': 'u400', 'titre': 'Eau micellaire démaquillante 400ml', 'composition': compo}]
        fiches = [{'id': 'f', 'libelle': 'NUXE EAU DEMAQ MICELLAIRE FL200ML'}]
        page, verdict, _ = collecte.attribue(pages, fiches, 'Nuxe')['f']
        self.assertEqual(verdict, 'attribuee')

    def test_egalite_compositions_differentes(self):
        pages = [{'url': 'a', 'titre': 'Eau micellaire démaquillante', 'composition': 'Aqua, Glycerin, Parfum'},
                 {'url': 'b', 'titre': 'Eau micellaire démaquillante', 'composition': 'Aqua, Niacinamide, Panthenol'}]
        fiches = [{'id': 'f', 'libelle': 'NUXE EAU DEMAQ MICELLAIRE FL200ML'}]
        page, verdict, _ = collecte.attribue(pages, fiches, 'Nuxe')['f']
        self.assertIsNone(page)
        self.assertEqual(verdict, 'ambigu')


PAGE_VIDAL = """
<div class="block"><h2>Données administratives</h2>
<div><span>AVENE BODY Gel gommage douceur T /200ml</span><span>Supprim&eacute;</span>
<p>Remplacé par AVENE BODY Gel gommage douceur T/200ml</p>
<dl><dt>Code&nbsp;EAN</dt><dd>3282770110944</dd><dt>Labo. Distributeur</dt><dd>Avène</dd></dl></div>
<div><span>AVENE BODY Gel gommage douceur T/200ml</span><span>Commercialis&eacute;</span>
<dl><dt>Code&nbsp;EAN</dt><dd>3282770152791</dd><dt>Remboursement</dt><dd>NR</dd></dl></div>
</div>"""


class TestVidal(unittest.TestCase):
    """Statut par le code EAN sur vidal.fr : jamais par ressemblance de nom."""

    def test_presentations_lues(self):
        ps = vidal.presentations(PAGE_VIDAL)
        self.assertEqual([(p['statut'], p['ean']) for p in ps],
                         [('Supprimé', '3282770110944'), ('Commercialisé', '3282770152791')])
        self.assertEqual(ps[0]['libelle'], 'AVENE BODY Gel gommage douceur T /200ml')

    def test_code_13_au_lieu_du_code_ean(self):
        page = ('<h2>Données administratives</h2><span>BIODERMA PHOTODERM AKN SPF30 Fl/100ml</span>'
                '<span>Commercialisé</span><dt>Code ACL</dt><dd>5368934</dd>'
                '<dt>Code 13</dt><dd>3401353689343</dd>')
        self.assertEqual([p['ean'] for p in vidal.presentations(page)], ['3401353689343'])

    def test_code_13_et_code_ean_tous_deux_gardes(self):
        page = ('<h2>Données administratives</h2><span>ST PRO Genouillère T1</span><span>Commercialisé</span>'
                '<dt>Code ACL</dt><dd>4024730</dd><dt>Code 13</dt><dd>3401040247306</dd>'
                '<dt>Code EAN</dt><dd>4049772348565</dd>'
                '<span>ST PRO Genouillère T2</span><span>Supprimé</span><dt>Code EAN</dt><dd>4049772348572</dd>')
        ps = vidal.presentations(page)
        self.assertEqual(ps[0]['codes'], ['3401040247306', '4049772348565'])
        statuts = vidal.etablit([{'id': 'a', 'ean': '3401040247306'}, {'id': 'b', 'ean': '4049772348565'},
                                 {'id': 'c', 'ean': '4049772348572'}], {'u': ps})
        self.assertEqual({k: v['statut'] for k, v in statuts.items()},
                         {'a': 'commercialisé', 'b': 'commercialisé', 'c': 'arrêté'})

    def test_presentation_sans_code_ne_prend_pas_celui_de_la_suivante(self):
        page = ('<h2>Données administratives</h2><span>PRODUIT A T/50ml</span><span>Supprimé</span>'
                '<dt>Labo.</dt><dd>X</dd><span>PRODUIT A T/100ml</span><span>Commercialisé</span>'
                '<dt>Code EAN</dt><dd>3401000000002</dd>')
        self.assertEqual([(p['libelle'], p['statut'], p['ean']) for p in vidal.presentations(page)],
                         [('PRODUIT A T/100ml', 'Commercialisé', '3401000000002')])

    def test_page_sans_presentation(self):
        self.assertEqual(vidal.presentations('<p>Commercialisé Code EAN 3282770110944</p>'), [])

    def test_statut_par_code_seul(self):
        releves = {'u': vidal.presentations(PAGE_VIDAL)}
        fiches = [{'id': 'arretee', 'ean': '3282770110944'},
                  {'id': 'vendue', 'ean': '03282770152791'},
                  {'id': 'meme_nom_autre_code', 'ean': '3282770999999'}]
        statuts = vidal.etablit(fiches, releves)
        self.assertEqual(statuts['arretee']['statut'], 'arrêté')
        self.assertEqual(statuts['vendue']['statut'], 'commercialisé')
        self.assertNotIn('meme_nom_autre_code', statuts)
        self.assertEqual(statuts['arretee']['preuves'][0]['page'], 'u')

    def test_un_code_vendu_ailleurs_l_emporte(self):
        releves = {'a': [{'libelle': 'X T/50ml', 'statut': 'Supprimé', 'ean': '3401000000001'}],
                   'b': [{'libelle': 'X T/50ml', 'statut': 'Commercialisé', 'ean': '3401000000001'}]}
        statuts = vidal.etablit([{'id': 'f', 'ean': '3401000000001'}], releves)
        self.assertEqual(statuts['f']['statut'], 'commercialisé')

    def test_pages_de_marque(self):
        urls = ['https://www.vidal.fr/parapharmacie/la-roche-posay-toleriane-creme-123.html',
                'https://www.vidal.fr/parapharmacie/roche-posay-effaclar-gel-456.html',
                'https://www.vidal.fr/parapharmacie/avene-cicalfate-creme-789.html',
                'https://www.vidal.fr/parapharmacie/classification.html']
        self.assertEqual(vidal.pages_de_marque(urls, 'LA ROCHE POSAY'), urls[:2])
        self.assertEqual(vidal.pages_de_marque(urls, 'Avène'), [urls[2]])
        self.assertEqual(vidal.pages_de_marque(urls, '-'), [])

    def test_ordre_de_lecture(self):
        pages = {'A': ['a1', 'a2'], 'B': ['b%d' % i for i in range(10)], 'C': ['c1']}
        nb = {'A': 4, 'B': 5, 'C': 1}
        self.assertEqual(vidal.ordre_de_lecture(nb, pages, 3), ['a1', 'a2', 'c1'])


if __name__ == '__main__':
    unittest.main(verbosity=2)
