"""
Formulaire STEG : analyse par positions (steg_layout) et contrôles champ par champ.
Données synthétiques (aucune facture réelle).
"""
import copy
import unittest

from app.pipeline.extraction import steg_layout as SL


def W(text, x, y, w=None, h=10):
    w = w or max(6 * len(text), 6)
    return {"text": text, "x0": x, "x1": x + w, "y0": y, "y1": y + h}


# Mise en page simplifiée d'une facture STEG (coordonnées en pixels)
WORDS = [
    W("Référence", 30, 20), W("36609", 200, 20), W("797", 245, 20), W("5", 275, 20),
    W("N°Dépannage", 600, 40), W("72394644", 760, 40),
    W("District", 600, 60), W("SFAX", 760, 60), W("OUEST", 800, 60),
    W("CLIENT", 30, 60), W("TEST,", 90, 60), W("RUE", 140, 60), W("EXEMPLE", 175, 60),
    W("FACTURE", 700, 80), W("SUR", 760, 80), W("RELEVE", 790, 80),
    W("2026-10-20", 640, 100), W("2026-06-25", 760, 100),
    W("CONSOMMATION", 30, 130), W("&", 120, 130), W("SERVICES", 135, 130),
    # en-têtes de colonnes
    W("TVA(%)", 40, 170), W("Montant", 120, 165), W("HT(4)", 125, 178), W("P.U.(3)", 270, 170),
    W("Moyenne", 350, 165), W("Mensuelle", 350, 178), W("Quantité", 480, 170), W("Nouveau", 590, 178),
    W("Ancien", 680, 178), W("Nbre", 760, 165), W("Mois", 760, 178), W("Puissance", 860, 165),
    W("Débit", 870, 178), W("Libellés", 1050, 170),
    # ligne avec index (1re tranche) + 2e tranche
    W("7", 80, 220), W("174.400", 170, 220), W("0.218", 290, 220), W("296", 440, 220), W("800", 520, 220),
    W("60524", 600, 220), W("59340", 690, 220), W("4", 780, 220), W("2", 880, 220),
    W("236645", 1000, 220), W("ECLAIRAGE", 1060, 220),
    W("13", 70, 240), W("130.944", 170, 240), W("0.341", 290, 240), W("384", 520, 240), W("ECLAIRAGE", 1060, 240),
    W("Redevances", 900, 260), W("Fixes", 980, 260),
    W("19", 70, 280), W("5.600", 180, 280), W("0.700", 290, 280), W("4", 780, 280), W("ECLAIRAGE", 1060, 280),
    W("310.944", 40, 300), W("Total", 140, 300), W("Electricité", 180, 300),
    W("0", 60, 320), W("Total", 140, 320), W("Gaz", 180, 320),
    W("0", 60, 340), W("Total", 140, 340), W("Services", 180, 340),
    W("310.944", 40, 360), W("Total", 140, 360), W("Consommation", 180, 360), W("&", 270, 360), W("Services", 285, 360),
    # montants et taxes
    W("Total/", 630, 380), W("P.U/", 700, 380), W("Qté/", 750, 380), W("Taxes", 1080, 380),
    W("363.209", 40, 400), W("MONTANT", 200, 400), W("TOTAL", 260, 400),
    W("5.920", 620, 400), W("5", 705, 400), W("1184", 770, 400), W("Contribution", 860, 400), W("CL", 940, 400), W("(6)", 960, 400),
    W("0", 60, 420), W("Arriérés", 250, 420),
    W("3.730", 620, 420), W("Contribution", 860, 420), W("RTT(7)", 940, 420),
    W("-0.153", 40, 440), W("Paiements", 200, 440), W("précédents", 270, 440),
    W("5.920", 620, 440), W("5", 705, 440), W("FTE", 860, 440), W("(Electricité)", 890, 440), W("(8)", 970, 440),
    W("36.695", 615, 460), W("TVA", 860, 460), W("(10)", 900, 460),
    W("52.265", 615, 480), W("TOTAL", 860, 480), W("TAXES", 910, 480), W("(15)", 960, 480),
    W("363.000", 40, 510), W("(19)", 180, 505),
    W("TROIS", 400, 512), W("CENT", 440, 512), W("SOIXANTE-TROIS", 480, 512), W("DINARS", 580, 512),
    W("Montant", 200, 525), W("à", 250, 525), W("payer", 262, 525),
    W("2026-11-15", 800, 525), W("2027-02-23", 1000, 525),
    W("0701", 560, 600), W("363.000", 720, 600), W("00003660979750", 850, 600), W("8R", 1080, 600),
    W("Code", 560, 620), W("Montant", 720, 620), W("Référence", 880, 620), W("Clé", 1080, 620),
]


class TestStegLayout(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.d = SL.parse_steg(WORDS, source="test")

    def test_entete(self):
        e = self.d["entete"]
        self.assertEqual(e["reference"], "36609 797 5")
        self.assertEqual(e["n_depannage"], "72394644")
        self.assertEqual(e["district"], "SFAX OUEST")
        self.assertEqual(e["type_facture"], "FACTURE SUR RELEVE")
        self.assertEqual((e["periode_du"], e["periode_au"]), ("2026-06-25", "2026-10-20"))
        self.assertEqual(e["client_nom"], "CLIENT TEST")

    def test_puissance_et_pu_sont_deux_colonnes(self):
        l0 = self.d["electricite"]["lignes"][0]
        self.assertEqual(l0["puissance"], 2)
        self.assertEqual(l0["pu"], 0.218)
        self.assertEqual((l0["compteur"], l0["libelle"]), ("236645", "ECLAIRAGE"))
        self.assertEqual((l0["index_ancien"], l0["index_nouveau"], l0["quantite"]), (59340, 60524, 800))
        self.assertEqual(l0["nb_mois"], 4)
        self.assertEqual(self.d["electricite"]["redevances"][0]["montant_ht"], 5.6)

    def test_totaux_taxes_montants_ccp(self):
        d = self.d
        self.assertEqual(d["electricite"]["total"], 310.944)
        self.assertEqual(d["total_conso_services"], 310.944)
        self.assertEqual(d["taxes"]["contribution_cl"], {"qte": 1184, "pu": 5, "total": 5.92})
        self.assertEqual(d["taxes"]["total"], 52.265)
        m = d["montants"]
        self.assertEqual((m["montant_total"], m["paiements_precedents"], m["montant_a_payer"]), (363.209, -0.153, 363.0))
        self.assertEqual(m["montant_lettres"], "TROIS CENT SOIXANTE-TROIS DINARS")
        self.assertEqual((m["date_limite"], m["date_prochaine_releve"]), ("2026-11-15", "2027-02-23"))
        self.assertEqual((d["ccp"]["code"], d["ccp"]["montant"], d["ccp"]["cle"]), ("0701", 363.0, "8R"))

    def test_controles_conformes(self):
        ko = [c for c in SL.form_controls(self.d) if not c["ok"]]
        self.assertEqual(ko, [])

    def test_tranches_et_anomalies_champ(self):
        d = copy.deepcopy(self.d)
        d["electricite"]["lignes"][0]["index_nouveau"] = 60600        # écart d'index
        d["montants"]["montant_a_payer"] = 400                         # (19) faux
        ko = {c["champ"] for c in SL.form_controls(d) if not c["ok"]}
        self.assertIn("electricite.lignes.0.quantite", ko)
        self.assertIn("montants.montant_a_payer", ko)
        self.assertIn("ccp.montant", ko)  # le bulletin CCP (363) ne correspond plus à (19)

    def test_photovoltaique(self):
        d = SL.empty_steg()
        d["electricite"]["lignes"] = [
            dict(SL.empty_line(), compteur="022", libelle="PROSOL", index_ancien=20108, index_nouveau=20590, quantite=482),
            dict(SL.empty_line(), compteur="022", libelle="ECLAIRAGE", index_ancien=24078, index_nouveau=25442, quantite=1364),
            dict(SL.empty_line(), libelle="SOLDE", quantite=882, pu=0.341, montant_ht=300.762),
        ]
        SL.derive_pv(d)
        pv = d["photovoltaique"]
        self.assertTrue(pv["actif"])
        self.assertEqual((pv["injection"]["quantite"], pv["soutirage"]["quantite"], pv["energie_nette"]), (482, 1364, 882))
        self.assertEqual([c for c in SL.form_controls(d) if not c["ok"]], [])
        pv["energie_nette"] = 900
        self.assertIn("photovoltaique.energie_nette", {c["champ"] for c in SL.form_controls(d) if not c["ok"]})

    def test_compteur_recapitulatif_et_tranches(self):
        """Ligne compteur = quantité totale (P.U. nul), TRANCHE1/2/3 = détail : jamais additionnés."""
        from app.pipeline.validation.steg_rules import check_steg_controls
        d = SL.empty_steg()
        d["electricite"]["lignes"] = [
            dict(SL.empty_line(), compteur="100001", libelle="ECLAIRAGE", index_ancien=40000, index_nouveau=41429,
                 quantite=1429, pu=0, nb_mois=4, puissance=7),
            dict(SL.empty_line(), libelle="TRANCHE1", quantite=800, pu=0.176, montant_ht=140.8, tva=13),
            dict(SL.empty_line(), libelle="TRANCHE2", quantite=400, pu=0.218, montant_ht=87.2, tva=13),
            dict(SL.empty_line(), libelle="TRANCHE3", quantite=229, pu=0.341, montant_ht=78.089, tva=13),
        ]
        d["electricite"]["total"] = 306.089
        d["taxes"]["contribution_cl"] = {"qte": 1429, "pu": 5, "total": 7.145}
        d["taxes"]["fte_electricite"] = {"qte": 1429, "pu": 1, "total": 1.429}
        det = SL.to_details(d)
        self.assertEqual(det["elec_qte"], 1429)
        self.assertEqual(det["index"][0]["qte"], 1429)
        self.assertEqual(det["somme_lignes_elec"], 306.089)
        ctr = {c["code"]: c for c in check_steg_controls(det)}
        for code in ("STEG_CONTRIBUTION_CL", "STEG_FTE_ELECTRICITE", "STEG_QUANTITE_INDEX", "STEG_TOTAL_ELECTRICITE"):
            self.assertTrue(ctr[code]["ok"], code)
        self.assertEqual(ctr["STEG_FTE_ELECTRICITE"]["attendu"], 1.429)
        self.assertEqual([c for c in SL.form_controls(d) if not c["ok"]], [])
        # une tranche fausse est signalée
        d["electricite"]["lignes"][3]["quantite"] = 300
        self.assertIn("electricite.lignes.0.quantite", {c["champ"] for c in SL.form_controls(d) if not c["ok"]})

    def test_taxes_sans_pu_non_verifiables(self):
        from app.pipeline.validation.steg_rules import check_steg_controls
        ctr = check_steg_controls({"elec_qte": 1429, "contribution_cl": 7.145, "fte_electricite": 1.429})
        self.assertNotIn("STEG_CONTRIBUTION_CL", {c["code"] for c in ctr})   # aucun taux fixe


if __name__ == "__main__":
    unittest.main()
