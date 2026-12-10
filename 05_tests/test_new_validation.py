import json
from app.pipeline.validation import FinancialReconciliator

def run_tests():
    reconciliator = FinancialReconciliator()
    
    # Cas 1 : Facture parfaite
    perfect_invoice = {
        "invoice_number": "INV-001",
        "invoice_date": "2023-01-01",
        "seller": "Acme Corp",
        "client": "Globex",
        "subtotal": 100.0,
        "tax": 20.0,
        "total": 120.0,
        "table": {
            "rows": [
                {"desc": "Item 1", "qty": 2, "price": 50.0, "amount": 100.0}
            ]
        }
    }
    res1 = reconciliator.reconcile_invoice(perfect_invoice)
    print("Cas 1 (Parfaite) - Final Score:", res1["confidence_score"] * 100, "%")
    assert res1["confidence_score"] > 0.95

    # Cas 2 : Prix unitaires absents => Completeness faible
    missing_price = perfect_invoice.copy()
    missing_price["table"] = {
        "rows": [
            {"desc": "Item 1", "qty": 2, "amount": 100.0}
        ]
    }
    res2 = reconciliator.reconcile_invoice(missing_price)
    print("Cas 2 (Prix absent) - Final Score:", res2["confidence_score"] * 100, "%")
    
    # Cas 3 : Date absente => Anomalie critique
    missing_date = perfect_invoice.copy()
    missing_date["invoice_date"] = None
    res3 = reconciliator.reconcile_invoice(missing_date)
    print("Cas 3 (Date absente) - Final Score:", res3["confidence_score"] * 100, "%")
    
    # Cas 4 : Total incorrect => Financial Score faible
    invalid_total = perfect_invoice.copy()
    invalid_total["total"] = 150.0
    res4 = reconciliator.reconcile_invoice(invalid_total)
    print("Cas 4 (Total incorrect) - Final Score:", res4["confidence_score"] * 100, "%")
    
    # Cas 5 : Lignes manquantes => Completeness faible
    missing_rows = perfect_invoice.copy()
    missing_rows["table"] = {"rows": []}
    res5 = reconciliator.reconcile_invoice(missing_rows)
    print("Cas 5 (Lignes manquantes) - Final Score:", res5["confidence_score"] * 100, "%")

    print("\n--- TEST REUSSI ---")

if __name__ == "__main__":
    run_tests()
