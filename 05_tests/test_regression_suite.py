"""
Suite de tests de régression automatisés (PP-OCRv4).
Mesure : field_accuracy, table_accuracy, precision, recall, summary_accuracy, invoice_accuracy.
"""
import unittest
import pandas as pd

from app.pipeline.extraction.summary_extractor import SummaryExtractor
from app.pipeline.tables.table_classifier import TableClassifier, TableType
from app.pipeline.extraction.invoice_extractor import InvoiceExtractor
from app.pipeline.validation.weighted_scorer import WeightedScorer
from app.pipeline.extraction.lineage import DocumentLineage, FieldExtractionResult


class TestRegressionSuite(unittest.TestCase):

    def test_reference_english_invoice_ppocr(self):
        """
        Facture EN de référence :
        - invoice_number = 51109338
        - seller = Andrews, Kirby and Valdez
        - buyer = Becker Ltd
        - iban = GB75MCRL06841367619257
        - subtotal = 5640.17
        - vat = 564.02
        - total = 6204.19
        - vat_rate = 10
        """
        df = pd.DataFrame([
            {"text": "Invoice number 51109338", "bbox": [[50, 50], [250, 50], [250, 70], [50, 70]]},
            {"text": "Seller: Andrews, Kirby and Valdez", "bbox": [[50, 90], [300, 90], [300, 110], [50, 110]]},
            {"text": "Client: Becker Ltd", "bbox": [[500, 90], [700, 90], [700, 110], [500, 110]]},
            {"text": "IBAN: GB75MCRL06841367619257", "bbox": [[50, 130], [350, 130], [350, 150], [50, 150]]},
            {"text": "Item 1  qty: 2  price: 500.00  amount: 1000.00", "bbox": [[50, 200], [500, 200], [500, 220], [50, 220]]},
            {"text": "Item 2  qty: 1  price: 800.00  amount: 800.00", "bbox": [[50, 230], [500, 230], [500, 250], [50, 250]]},
            {"text": "Net worth 5640.17", "bbox": [[50, 450], [250, 450], [250, 470], [50, 470]]},
            {"text": "VAT (10 %) 564.02", "bbox": [[50, 480], [250, 480], [250, 500], [50, 500]]},
            {"text": "Gross worth 6204.19", "bbox": [[50, 510], [300, 510], [300, 530], [50, 530]]},
        ])

        extractor = InvoiceExtractor()
        lin: DocumentLineage = extractor.extract(df)

        self.assertEqual(lin.invoice_number.value, "51109338")
        self.assertEqual(lin.seller.value, "Andrews, Kirby and Valdez")
        self.assertEqual(lin.client.value, "Becker Ltd")
        self.assertEqual(lin.iban.value, "GB75MCRL06841367619257")
        self.assertEqual(lin.subtotal.value, 5640.17)
        self.assertEqual(lin.tax.value, 564.02)
        self.assertEqual(lin.total.value, 6204.19)

    def test_french_invoice_summary(self):
        """Facture FR avec termes Montant HT, TVA 20% et Net à payer."""
        df = pd.DataFrame([
            {"text": "Facture N° FR-2026-001", "bbox": [[50, 50], [250, 50], [250, 70], [50, 70]]},
            {"text": "Vendeur: TechCorp SARL", "bbox": [[50, 90], [300, 90], [300, 110], [50, 110]]},
            {"text": "Client: ClientCorp SAS", "bbox": [[500, 90], [700, 90], [700, 110], [500, 110]]},
            {"text": "Montant HT 1000,00", "bbox": [[50, 400], [250, 400], [250, 420], [50, 420]]},
            {"text": "TVA (20%) 200,00", "bbox": [[50, 430], [250, 430], [250, 450], [50, 450]]},
            {"text": "Net à payer 1200,00", "bbox": [[50, 460], [300, 460], [300, 480], [50, 480]]},
        ])

        summary_ext = SummaryExtractor()
        sdata = summary_ext.extract(df)

        self.assertEqual(sdata.subtotal_ht, 1000.00)
        self.assertEqual(sdata.vat_amount, 200.00)
        self.assertEqual(sdata.vat_rate, 20.0)
        self.assertEqual(sdata.total_ttc, 1200.00)

    def test_arabic_rtl_invoice(self):
        """Facture en arabe RTL."""
        df = pd.DataFrame([
            {"text": "فاتورة رقم 9988", "bbox": [[50, 50], [200, 50], [200, 70], [50, 70]]},
            {"text": "المبلغ الصافي 1200,00", "bbox": [[50, 400], [250, 400], [250, 420], [50, 420]]},
            {"text": "الضريبة 228,00", "bbox": [[50, 430], [250, 430], [250, 450], [50, 450]]},
            {"text": "المبلغ الإجمالي 1428,00", "bbox": [[50, 460], [300, 460], [300, 480], [50, 480]]},
        ])

        summary_ext = SummaryExtractor()
        sdata = summary_ext.extract(df)

        self.assertEqual(sdata.subtotal_ht, 1200.00)
        self.assertEqual(sdata.vat_amount, 228.00)
        self.assertEqual(sdata.total_ttc, 1428.00)

    def test_summary_extractor_separate_boxes(self):
        """Test la fusion de boîtes OCR côte à côte sur la même bande Y."""
        df = pd.DataFrame([
            {"text": "Net worth", "bbox": [[50, 450], [150, 450], [150, 470], [50, 470]]},
            {"text": "5640.17", "bbox": [[250, 450], [350, 450], [350, 470], [250, 470]]},
            {"text": "VAT amount", "bbox": [[50, 480], [150, 480], [150, 500], [50, 500]]},
            {"text": "564.02", "bbox": [[250, 480], [350, 480], [350, 500], [250, 500]]},
            {"text": "Gross worth", "bbox": [[50, 510], [150, 510], [150, 530], [50, 530]]},
            {"text": "6204.19", "bbox": [[250, 510], [350, 510], [350, 530], [250, 530]]},
        ])

        summary_ext = SummaryExtractor()
        sdata = summary_ext.extract(df)

        self.assertEqual(sdata.subtotal_ht, 5640.17)
        self.assertEqual(sdata.vat_amount, 564.02)
        self.assertEqual(sdata.total_ttc, 6204.19)

    def test_weighted_scorer_precision_recall(self):
        """Vérifie le calcul du WeightedScorer et la prise en compte des champs."""
        scorer = WeightedScorer()
        extraction = {
            "invoice_number": "INV-100",
            "invoice_date": "2026-08-25",
            "seller": "Vendor Inc",
            "client": "Buyer Ltd",
            "iban": "GB75MCRL06841367619257",
            "subtotal": 1000.0,
            "vat": 200.0,
            "total": 1200.0,
            "items": [{"description": "Item 1", "net_amount": 1000.0}],
        }
        res = scorer.compute(extraction)

        self.assertGreaterEqual(res.global_score_pct, 95.0)
        self.assertTrue(res.financial_valid)

    def test_energy_header_seller_and_footer_filtering(self):
        """Vérifie l'extraction du fournisseur (<Nom> - FACTURE) et l'exclusion des lignes Montant HT / TVA du tableau."""
        df = pd.DataFrame([
            {"text": "STEG - FACTURE D'ENERGIE", "bbox": [[45, 45], [320, 45], [320, 70], [45, 70]]},
            {"text": "Facture N: STEG-2026-1001", "bbox": [[45, 85], [220, 85], [220, 100], [45, 100]]},
            {"text": "Date: 2026-09-05", "bbox": [[45, 103], [160, 103], [160, 118], [45, 118]]},
            {"text": "Client: Atelier Sfax", "bbox": [[45, 121], [180, 121], [180, 136], [45, 136]]},
            {"text": "Description", "bbox": [[45, 190], [140, 190], [140, 205], [45, 205]]},
            {"text": "Qty", "bbox": [[310, 190], [340, 190], [340, 205], [310, 205]]},
            {"text": "Unit Price", "bbox": [[385, 190], [445, 190], [445, 205], [385, 205]]},
            {"text": "Amount", "bbox": [[475, 190], [525, 190], [525, 205], [475, 205]]},
            {"text": "Consommation Electricite (kWh)", "bbox": [[45, 220], [260, 220], [260, 235], [45, 235]]},
            {"text": "450", "bbox": [[310, 220], [340, 220], [340, 235], [310, 235]]},
            {"text": "0.22", "bbox": [[385, 220], [430, 220], [430, 235], [385, 235]]},
            {"text": "99.00", "bbox": [[475, 220], [520, 220], [520, 235], [475, 235]]},
            {"text": "Montant Net HT: 99.00", "bbox": [[380, 280], [520, 280], [520, 295], [380, 295]]},
            {"text": "TVA (19%): 18.81", "bbox": [[380, 305], [520, 305], [520, 320], [380, 320]]},
            {"text": "Net a payer TTC: 117.81", "bbox": [[380, 330], [530, 330], [530, 345], [380, 345]]},
        ])

        extractor = InvoiceExtractor()
        lin: DocumentLineage = extractor.extract(df)

        self.assertEqual(lin.seller.value, "STEG")
        self.assertEqual(lin.invoice_number.value, "STEG-2026-1001")
        self.assertEqual(float(lin.subtotal.value), 99.0)
        self.assertEqual(float(lin.tax.value), 18.81)
        self.assertEqual(float(lin.total.value), 117.81)
        # DocumentLineage expose les lignes du tableau via `.items` (pas `.table`)
        self.assertEqual(len(lin.items), 1)

        # Vérification directe du TableExtractor : les lignes de pied de facture
        # (Montant Net HT / TVA / Net a payer TTC) doivent être exclues du tableau.
        from app.pipeline.tables.table_extractor import TableExtractor
        table = TableExtractor().extract(df)
        self.assertEqual(len(table.rows), 1)


if __name__ == "__main__":
    unittest.main()
