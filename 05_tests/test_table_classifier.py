"""
Tests unitaires pour TableClassifier.
"""
import unittest
from app.pipeline.tables.table_classifier import TableClassifier, TableType


class TestTableClassifier(unittest.TestCase):

    def test_classify_products_table(self):
        headers = ["Description", "Qty", "Unit Price", "Amount"]
        rows = [
            {"Description": "Product A", "Qty": 2, "Unit Price": 50.0, "Amount": 100.0},
            {"Description": "Product B", "Qty": 1, "Unit Price": 150.0, "Amount": 150.0},
            {"Description": "Product C", "Qty": 5, "Unit Price": 10.0, "Amount": 50.0},
        ]
        classifier = TableClassifier()
        res = classifier.classify(headers, rows)
        self.assertEqual(res.table_type, TableType.PRODUCTS_TABLE)
        self.assertGreater(res.confidence, 0.5)

    def test_classify_vat_table(self):
        headers = ["VAT Rate", "Net worth", "VAT", "Gross worth"]
        rows = [
            {"VAT Rate": "19%", "Net worth": 300.0, "VAT": 57.0, "Gross worth": 357.0},
        ]
        classifier = TableClassifier()
        res = classifier.classify(headers, rows)
        self.assertEqual(res.table_type, TableType.VAT_TABLE)

    def test_classify_bank_table(self):
        headers = ["Bank Name", "IBAN", "SWIFT/BIC"]
        rows = [
            {"Bank Name": "BNP Paribas", "IBAN": "FR7612345678901234567890123", "SWIFT/BIC": "BNPAFRPP"},
        ]
        classifier = TableClassifier()
        res = classifier.classify(headers, rows)
        self.assertEqual(res.table_type, TableType.BANK_TABLE)


if __name__ == "__main__":
    unittest.main()
