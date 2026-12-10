"""
Tests unitaires pour WeightedScorer.
"""
import unittest
from app.pipeline.validation.weighted_scorer import WeightedScorer


class TestWeightedScorer(unittest.TestCase):

    def test_weighted_scorer_perfect_invoice(self):
        extraction = {
            "invoice_number": "INV-2026-001",
            "invoice_date": "2026-08-25",
            "seller": "Acme Corp",
            "client": "TechClient SA",
            "iban": "FR7612345678901234567890123",
            "subtotal": 1000.0,
            "tax": 200.0,
            "total": 1200.0,
            "items": [
                {"description": "Item 1", "net_amount": 600.0, "quantity": 2, "unit_price": 300.0},
                {"description": "Item 2", "net_amount": 400.0, "quantity": 1, "unit_price": 400.0},
            ],
        }

        scorer = WeightedScorer()
        res = scorer.compute(extraction)

        self.assertTrue(res.financial_valid)
        self.assertGreaterEqual(res.global_score, 0.95)
        self.assertEqual(res.confidence_boost, 0.10)

    def test_weighted_scorer_missing_fields(self):
        extraction = {
            "invoice_number": "INV-2026-002",
            "invoice_date": None,
            "seller": "Acme Corp",
            "client": None,
            "subtotal": 500.0,
            "tax": 100.0,
            "total": 600.0,
            "items": [],
        }

        scorer = WeightedScorer()
        res = scorer.compute(extraction)

        self.assertTrue(res.financial_valid)
        self.assertLess(res.global_score, 0.80)
        self.assertIn("invoice_date", res.reasoning)
        self.assertIn("❌ MISSING", res.reasoning["invoice_date"])


if __name__ == "__main__":
    unittest.main()
