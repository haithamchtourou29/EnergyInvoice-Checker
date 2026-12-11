"""
Non-régression sur deux factures STEG réelles dont toutes les alertes étaient fausses.
Les contrôles sont exécutés sur les valeurs DÉJÀ EXTRAITES (fixtures anonymisées), sans OCR.

  - #287 : ligne compteur récapitulative + TRANCHE1/2/3, CL 5 millimes, FTE 1 millime
  - facture professionnelle : FACTURE INTERMEDIAIRE (index non relevé), FTE au prorata (Qté vide),
               redevances gaz = débit × mois × P.U., TVA vide sur une redevance (19 %)
"""
import json
import unittest
from pathlib import Path

from app.pipeline.extraction import steg_layout as SL
from app.pipeline.validation.steg_rules import check_steg_controls, score_controle

FIX = Path(__file__).resolve().parent / "fixtures"


def charger(nom):
    return json.loads((FIX / nom).read_text(encoding="utf-8"))


def anomalies(d):
    controles = check_steg_controls(SL.to_details(d))
    champs = SL.form_controls(d)
    return ([c["code"] for c in controles if c["ok"] is False] +
            [c["champ"] for c in champs if not c["ok"]]), controles


class TestStegNonRegression(unittest.TestCase):
    def test_287_aucune_anomalie(self):
        ko, controles = anomalies(charger("steg_287_tranches.json"))
        self.assertEqual(ko, [])
        par_code = {c["code"]: c for c in controles}
        self.assertEqual((par_code["STEG_CONTRIBUTION_CL"]["attendu"], par_code["STEG_CONTRIBUTION_CL"]["lu"]), (7.145, 7.145))
        self.assertEqual((par_code["STEG_FTE_ELECTRICITE"]["attendu"], par_code["STEG_FTE_ELECTRICITE"]["lu"]), (1.429, 1.429))

    def test_intermediaire_prorata_aucune_anomalie(self):
        d = charger("steg_intermediaire_prorata.json")
        ko, controles = anomalies(d)
        self.assertEqual(ko, [])
        par_code = {}
        for c in controles:
            par_code.setdefault(c["code"], []).append(c)
        # facture intermédiaire : index non relevé → non vérifiable, pas une anomalie
        self.assertTrue(all(c["ok"] is None for c in par_code["STEG_QUANTITE_INDEX"]))
        # FTE au prorata (Qté vide) → non vérifiable
        self.assertIsNone(par_code["STEG_FTE_ELECTRICITE"][0]["ok"])
        self.assertIn("prorata", par_code["STEG_FTE_ELECTRICITE"][0]["regle"])
        # TVA (10) avec 19 % par défaut sur la redevance gaz
        self.assertEqual((par_code["STEG_TVA"][0]["attendu"], par_code["STEG_TVA"][0]["lu"]), (17.091, 17.091))
        # score : les non vérifiables ne comptent pas
        self.assertEqual(score_controle(1.0, controles), 1.0)

    def test_redevances_puissance_x_mois_x_pu(self):
        d = charger("steg_intermediaire_prorata.json")
        self.assertEqual(SL.redevance_quantite(d, "electricite", d["electricite"]["redevances"][0]), 24)   # 4 × 6
        self.assertEqual(SL.redevance_quantite(d, "gaz", d["gaz"]["redevances"][0]), 30)                  # 5 × 6
        items = {i["description"]: i for i in SL.steg_items(d)}
        gaz = next(i for k, i in items.items() if k.startswith("Redevances fixes gaz"))
        self.assertAlmostEqual(gaz["qty"] * gaz["unit_price"], gaz["amount"], places=3)                 # 30 × 0.150 = 4.500
        d["gaz"]["redevances"][0]["montant_ht"] = 0.9                                                    # ancien calcul faux
        self.assertIn("gaz.redevances.0.montant_ht", {c["champ"] for c in SL.form_controls(d) if not c["ok"]})

    def test_facture_sur_releve_garde_le_controle_index(self):
        d = charger("steg_intermediaire_prorata.json")
        d["entete"]["type_facture"] = "FACTURE SUR RELEVE"
        ko, _ = anomalies(d)
        self.assertIn("STEG_QUANTITE_INDEX", ko)      # 2756 → 2756 mais 432 kWh : incohérent sur un relevé

    def test_mention_prorata(self):
        d = charger("steg_287_tranches.json")
        d["taxes"]["fte_prorata"] = True
        # mention « التناسب » : FTE non recalculable par Qté × P.U., même si la Qté est imprimée
        ko, controles = anomalies(d)
        self.assertEqual(ko, [])
        fte = next(c for c in controles if c["code"] == "STEG_FTE_ELECTRICITE")
        self.assertEqual((fte["ok"], fte["regle"]), (None, "non vérifiable (prorata)"))

    def test_score_jamais_100_avec_anomalie(self):
        controles = [{"ok": True}, {"ok": True}, {"ok": False}, {"ok": None}]
        self.assertEqual(score_controle(1.0, controles), 0.667)


if __name__ == "__main__":
    unittest.main()
