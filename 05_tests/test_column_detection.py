"""
Détection des colonnes par mot-clé : « Puissance / Débit » et « P.U. (3) » sont deux
colonnes distinctes de la facture STEG. Le mot-clé « pu » ne doit reconnaître que P.U.
"""
import unittest

from app.pipeline.validation import FinancialReconciliator, header_matches

# Ligne STEG telle que reconstruite par l'OCR (en-têtes réels de la facture)
LIGNE_STEG = {
    "TVA(%)": "7",
    "Montant HT(4)": "174.400",
    "P.U.(3)": "0.218",
    "Moyenne Mensuelle": "296",
    "Quantité (1)": "800",
    "Nouveau": "60524",
    "Ancien": "59340",
    "Nbre de Mois": "4",
    "Puissance / Débit": "2",
    "Libellés": "236645 ECLAIRAGE",
}


class TestColumnDetection(unittest.TestCase):
    def test_pu_ne_reconnait_pas_puissance(self):
        self.assertFalse(header_matches("Puissance / Débit", "pu"))
        self.assertFalse(header_matches("puissance", "pu"))

    def test_pu_reconnait_les_variantes_de_prix_unitaire(self):
        for header in ("P.U.(3)", "PU", "PU HT", "pu ht", "P.U"):
            self.assertTrue(header_matches(header, "pu") or header_matches(header, "p.u"), header)

    def test_mots_cles_longs_restent_des_sous_chaines(self):
        self.assertTrue(header_matches("Montant HT(4)", "montant ht"))
        self.assertTrue(header_matches("unit_price", "price"))
        self.assertTrue(header_matches("vat_rate", "vat"))

    def test_reconciliateur_choisit_pu_et_pas_puissance(self):
        rec = FinancialReconciliator()
        self.assertEqual(rec._find_key(LIGNE_STEG, rec.PRICE_KEYWORDS), "P.U.(3)")
        self.assertEqual(rec._find_key(LIGNE_STEG, rec.QTY_KEYWORDS), "Quantité (1)")
        self.assertEqual(rec._find_key(LIGNE_STEG, rec.AMOUNT_KEYWORDS), "Montant HT(4)")

    def test_ligne_steg_correcte_sans_fausse_alerte(self):
        # 800 × 0.218 = 174.400 : aucune alerte INVALID_LINE_TOTAL (avant le correctif : 800 × 2)
        data = {"invoice_number": "1", "invoice_date": "2026-10-20", "seller": "STEG",
                "subtotal": 174.4, "tax": 0, "total": 174.4, "table": {"rows": [LIGNE_STEG]}}
        out = FinancialReconciliator(tolerance=0.01).reconcile_invoice(data)
        codes = [w["code"] for w in out["validation_warnings"]]
        self.assertNotIn("INVALID_LINE_TOTAL", codes)


if __name__ == "__main__":
    unittest.main()
