#!/usr/bin/env python3
"""
Agent Catalogue — tests de non-régression du moteur

Chaque test reprend un PIÈGE RÉEL rencontré sur le lot de 333 arbitrages de
décembre 2026. Ce ne sont pas des exemples inventés : ce sont les cas qui ont
fait choisir une mauvaise version avant correction. Les laisser passer, c'est
réécrire les mêmes erreurs.

    python3 scripts/catalogue/tests/test_moteur.py
"""
import os
import shutil
import sys
import tempfile
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import catalogue          # noqa: E402
import collecte            # noqa: E402
import codes_barres as cb  # noqa: E402
import inci                # noqa: E402
import verification        # noqa: E402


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


if __name__ == '__main__':
    unittest.main(verbosity=2)
