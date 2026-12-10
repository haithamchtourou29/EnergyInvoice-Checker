"""
Tests unitaires pour SummaryExtractor.
"""
import unittest
import pandas as pd

from app.pipeline.extraction.summary_extractor import SummaryExtractor, SummaryData


class TestSummaryExtractor(unittest.TestCase):

    def test_summary_extractor_english(self):
        df = pd.DataFrame([
            {"text": "INVOICE #12345", "bbox": [[50, 50], [200, 50], [200, 70], [50, 70]]},
            {"text": "Net worth 1 000,00", "bbox": [[50, 400], [250, 400], [250, 420], [50, 420]]},
            {"text": "VAT [19 %] 190,00", "bbox": [[50, 430], [250, 430], [250, 450], [50, 450]]},
            {"text": "Gross worth 1 190,00 EUR", "bbox": [[50, 460], [300, 460], [300, 480], [50, 480]]},
        ])

        extractor = SummaryExtractor()
        res: SummaryData = extractor.extract(df)

        self.assertEqual(res.subtotal_ht, 1000.00)
        self.assertEqual(res.vat_amount, 190.00)
        self.assertEqual(res.total_ttc, 1190.00)
        self.assertEqual(res.vat_rate, 19.0)
        self.assertEqual(res.currency, "EUR")
        self.assertGreater(res.detection_confidence, 0.5)

    def test_summary_extractor_french(self):
        df = pd.DataFrame([
            {"text": "Facture N° 2024-001", "bbox": [[50, 50], [200, 50], [200, 70], [50, 70]]},
            {"text": "Montant HT 500,00", "bbox": [[50, 500], [250, 500], [250, 520], [50, 520]]},
            {"text": "Montant TVA (20%) 100,00", "bbox": [[50, 530], [300, 530], [300, 550], [50, 550]]},
            {"text": "Total TTC 600,00 €", "bbox": [[50, 560], [250, 560], [250, 580], [50, 580]]},
        ])

        extractor = SummaryExtractor()
        res: SummaryData = extractor.extract(df)

        self.assertEqual(res.subtotal_ht, 500.00)
        self.assertEqual(res.vat_amount, 100.00)
        self.assertEqual(res.total_ttc, 600.00)
        self.assertEqual(res.currency, "EUR")

    def test_summary_extractor_arabic_rtl(self):
        df = pd.DataFrame([
            {"text": "فاتورة رقم 102", "bbox": [[50, 50], [200, 50], [200, 70], [50, 70]]},
            {"text": "المبلغ الصافي 250,00", "bbox": [[50, 600], [250, 600], [250, 620], [50, 620]]},
            {"text": "الضريبة 47,50", "bbox": [[50, 630], [200, 630], [200, 650], [50, 650]]},
            {"text": "المبلغ الإجمالي 297,50", "bbox": [[50, 660], [270, 660], [270, 680], [50, 680]]},
        ])

        extractor = SummaryExtractor()
        res: SummaryData = extractor.extract(df)

        self.assertEqual(res.subtotal_ht, 250.00)
        self.assertEqual(res.vat_amount, 47.50)
        self.assertEqual(res.total_ttc, 297.50)

    def test_summary_extractor_empty(self):
        df = pd.DataFrame()
        extractor = SummaryExtractor()
        res = extractor.extract(df)
        self.assertEqual(res.detection_confidence, 0.0)
        self.assertIsNone(res.subtotal_ht)


if __name__ == "__main__":
    unittest.main()
