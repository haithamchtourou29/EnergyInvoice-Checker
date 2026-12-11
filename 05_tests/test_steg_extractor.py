"""
Tests de l'extracteur des factures réelles STEG (couche texte PDF).
Le texte ci-dessous reproduit les lignes utiles d'une facture STEG réelle
(montants réels, nom et adresse remplacés).
"""
import unittest

from app.pipeline.extraction.steg_extractor import is_steg_invoice, extract_steg
from app.pipeline.validation import FinancialReconciliator
from app.pipeline.validation.steg_rules import check_steg_controls

STEG_TEXT = """CONSOMMATION & SERVICES
Electricité
Services
Prosol Electrique3
مجموع الخدمات(13) Services Total
Total Consommation & Services
MONTANT TOTAL
[ Imprimer la page ]
المرجع : 0 372 73316 : Référence
CLIENT TEST, ADRESSE TEST
FACTURE SUR RELEVE
من : 2026-08-03 إلي : 2026-10-05
Nouveau
القديم
Ancien
كهرباء
0 0 2 REPORT
0 482 20590 20108 2 7 02215800479200 PROSOL
0 1364 25442 24078 2 7 02215800479200 ECLAIRAGE
13 300.762 0.341 882 2 SOLDE:
المعاليم القارة(5)/ Fixes Redevances
19 9.800 0.700 2 7 ECLAIRAGE
310.562
غاز
المعاليم القارة(5) / Fixes Redevances
0
خدمات
314.510
314.510
مجموع اإلستهالك و الخدمات(14) 625.072
المبلغ(16) 679.981
دين غير مسدد(17) 0 +
دفوعات سابقة(18) -679.084
مساهمة الجماعات المحلّية(6) 882 5 4.410
معلوم اإلذاعة و التلفزة(7) 5.128
صندوق اإلنتقال الّطاقي)كهرباء((8) 5 4.410
صندوق اإلنتقال الّطاقي)غاز((9) 11.875
األداء على القيمة المضافة(10) 40.961
مجموع األداءات(15) 54.909
الرجاء الدفع قبل
2026-10-28
0
المبلغ المطلوب(19)
03/12/2026 19:04 STEG - Facture ref : 733163720
"""


def _flat(lineage):
    items = [{k: c.value for k, c in row.items()} for row in lineage.items]
    return {
        "invoice_number": lineage.invoice_number.value,
        "seller": lineage.seller.value,
        "subtotal": lineage.subtotal.value,
        "tax": lineage.tax.value,
        "total": lineage.total.value,
        "table": {"rows": items},
    }


class TestStegExtractor(unittest.TestCase):
    def test_detection(self):
        self.assertTrue(is_steg_invoice(STEG_TEXT))
        self.assertFalse(is_steg_invoice("Facture EDF\nTotal HT 120.00\nTotal TTC 144.00"))

    def test_champs_et_totaux(self):
        lineage, details = extract_steg(STEG_TEXT)
        self.assertEqual(lineage.invoice_number.value, "733163720")
        self.assertEqual(lineage.client.value, "CLIENT TEST")
        self.assertEqual(lineage.invoice_date.value, "05/10/2026")
        self.assertAlmostEqual(lineage.subtotal.value, 625.072)
        self.assertAlmostEqual(lineage.tax.value, 54.909)
        self.assertAlmostEqual(lineage.total.value, 679.981)
        self.assertAlmostEqual(details["tva_seule"], 40.961)

    def test_lignes(self):
        lineage, _ = extract_steg(STEG_TEXT)
        rows = [{k: c.value for k, c in r.items()} for r in lineage.items]
        self.assertEqual(len(rows), 3)
        self.assertEqual((rows[0]["qty"], rows[0]["unit_price"], rows[0]["amount"]), (882, 0.341, 300.762))
        self.assertEqual(rows[1]["qty"], 14)  # 2 mois × 7 kVA
        self.assertAlmostEqual(rows[2]["amount"], 314.51)

    def test_coherence_financiere(self):
        lineage, _ = extract_steg(STEG_TEXT)
        rec = FinancialReconciliator(tolerance=0.05).reconcile_invoice(_flat(lineage))
        self.assertNotEqual(rec.get("financial_validation"), "FAILED", rec.get("validation_summary"))

    def test_anomalie_detectee(self):
        faux = STEG_TEXT.replace("المبلغ(16) 679.981", "المبلغ(16) 699.981")
        lineage, _ = extract_steg(faux)
        rec = FinancialReconciliator(tolerance=0.05).reconcile_invoice(_flat(lineage))
        codes = [w["code"] for w in rec.get("validation_warnings", [])]
        self.assertIn("INVALID_TOTAL", codes)


class TestStegControls(unittest.TestCase):
    def _failed(self, text):
        _, details = extract_steg(text)
        return [c["code"] for c in check_steg_controls(details) if c["ok"] is False]

    def test_facture_reelle_coherente(self):
        _, details = extract_steg(STEG_TEXT)
        controls = check_steg_controls(details)
        self.assertEqual([c["code"] for c in controls if c["ok"] is False], [])
        verifies = {c["code"] for c in controls if c["ok"] is True}
        for code in ("STEG_TVA", "STEG_TOTAL_TAXES", "STEG_CONTRIBUTION_CL", "STEG_TOTAL_ELECTRICITE",
                     "STEG_TOTAL_CONSO", "STEG_MONTANT_A_PAYER", "STEG_DATES", "STEG_QUANTITE_INDEX"):
            self.assertIn(code, verifies)

    def test_montant_a_payer_avec_arrieres_et_paiements(self):
        # 679.981 + 0 - 679.084 = 0.897 -> 0 DT à payer ; une facture qui réclame 5 DT est fausse
        faux = STEG_TEXT.replace("2026-10-28\n0\nالمبلغ المطلوب(19)", "2026-10-28\n5.000\nالمبلغ المطلوب(19)")
        self.assertEqual(self._failed(faux), ["STEG_MONTANT_A_PAYER"])
        # arriérés de 100 DT non reportés dans le montant à payer
        faux = STEG_TEXT.replace("(17) 0 +", "(17) 100.000 +")
        self.assertEqual(self._failed(faux), ["STEG_MONTANT_A_PAYER"])

    def test_tva_et_taxes(self):
        self.assertIn("STEG_TVA", self._failed(STEG_TEXT.replace("(10) 40.961", "(10) 45.961")))
        self.assertIn("STEG_CONTRIBUTION_CL", self._failed(STEG_TEXT.replace("(6) 882 5 4.410", "(6) 882 5 6.410")))

    def test_index(self):
        faux = STEG_TEXT.replace("0 482 20590 20108", "0 482 20590 20208")
        self.assertIn("STEG_QUANTITE_INDEX", self._failed(faux))


if __name__ == "__main__":
    unittest.main()
