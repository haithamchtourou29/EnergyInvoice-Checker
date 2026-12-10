# File: 05_tests/test_validation.py
import sys
import io
import os
import tempfile
from pathlib import Path
# Fix encodage Windows pour afficher caracteres speciaux
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "01_backend"))

from app.pipeline.validation import FinancialReconciliator
from app.pipeline.pdf_converter import convert_pdf_to_image_bytes
from app.pipeline.ocr.paddle_engine import PaddleOCREngine
from app.pipeline.dataframe.dataframe_builder import DataFrameBuilder
from app.pipeline.extraction.invoice_extractor import InvoiceExtractor

# =============================================================================
# TEST 1 : Facture classique avec erreurs (Francais/Anglais)
# =============================================================================
print("=" * 60)
print("TEST 1 : Facture avec erreurs de calcul et TVA")
print("=" * 60)

raw_invoice_fr = {
    "doc_type": "invoice",
    "invoice_number": "INV-2026-009",
    "invoice_date": "09/07/2026",
    "seller": "Algiers Tech Supplies",
    "subtotal": "5 600,00 DA",
    "tax": "1000.00",
    "discount": "200.00",
    "total": "6 500,00",  # ERREUR : 5600 + 1000 - 200 = 6400 et non 6500
    "table": {
        "columns": ["Description", "Qty", "Unit Price", "Amount", "VAT [%]", "Tax"],
        "rows": [
            {
                "Description": "Ciment sac 50kg",
                "Qty": "10",
                "Unit Price": "350,00 DA",
                "Amount": "3 500.00",
                "VAT [%]": 16,
                "Tax Amount": 560.0,  # CORRECT : 3500 * 16% = 560
            },
            {
                "Description": "Brique rouge",
                "Qty": "100",
                "Unit Price": "18.0",
                "Amount": "1 700.0",  # ERREUR : 100 * 18 = 1800 pas 1700
                "VAT [%]": 16,
                "Tax Amount": 288.0,  # ERREUR apres correction : 1800 * 16% = 288
            },
            {
                "Description": "Gravier m3",
                "Qty": "2",
                "Unit Price": "150.0",
                "Amount": None,  # MANQUANT -> 2 * 150 = 300
                "VAT [%]": 16,
                "Tax Amount": None,  # MANQUANT -> sera calcule automatiquement
            },
        ],
    },
}

reconciliator = FinancialReconciliator(tolerance=0.01)
result_fr = reconciliator.reconcile_invoice(raw_invoice_fr)

print("\n[Alertes detectees]")
for w in result_fr["validation_warnings"]:
    print(f"  [WARNING] {w}")

print(f"\n[Resume] {result_fr['validation_summary']}")
print(f"[Score]  {result_fr['confidence_score'] * 100}%")

print("\n[Lignes corrigees]")
for i, row in enumerate(result_fr["table"]["rows"], 1):
    print(f"  Ligne {i}: {row.get('Description')} | Amount: {row.get('Amount')} | Tax: {row.get('Tax')}")


# =============================================================================
# TEST 2 : Facture en Arabe avec colonnes arabes
# =============================================================================
print("\n" + "=" * 60)
print("TEST 2 : Facture Arabe avec colonnes en arabe")
print("=" * 60)

raw_invoice_ar = {
    "doc_type": "invoice",
    "invoice_number": "2026-AR-001",
    "invoice_date": "09/07/2026",
    "seller": "BETBISKRA",
    "subtotal": None,
    "tax": None,
    "discount": None,
    "total": None,
    "table": {
        "columns": ["البيان", "الكمية", "السعر", "المبلغ"],
        "rows": [
            {
                "البيان": "حديد مستدير 12",
                "الكمية": 460,
                "السعر": 300.0,
                "المبلغ": 138000.0,  # CORRECT : 460 * 300 = 138000
            },
            {
                "البيان": "رمل 3-8",
                "الكمية": 11000,
                "السعر": 2000.0,
                "المبلغ": 99999.0,  # ERREUR : 11000 * 2000 = 22000000 ?
                                    # Non en fait c'est 11 tonnes x 2000 DA/t = 22000
            },
        ],
    },
}

result_ar = reconciliator.reconcile_invoice(raw_invoice_ar)

print("\n[Alertes detectees]")
for w in result_ar["validation_warnings"]:
    print(f"  [WARNING] {w}")

print(f"\n[Resume] {result_ar['validation_summary']}")
print(f"[Score]  {result_ar['confidence_score'] * 100}%")
print(f"[Sous-total calcule automatiquement] {result_ar['subtotal']}")

print("\n[Lignes corrigees]")
for i, row in enumerate(result_ar["table"]["rows"], 1):
    desc = row.get("\u0627\u0644\u0628\u064a\u0627\u0646") or row.get("Description", "?")
    amount = row.get("\u0627\u0644\u0645\u0628\u0644\u063a") or row.get("Amount", "?")
    print(f"  Ligne {i}: {desc} | Montant corrige: {amount}")


# =============================================================================
# TEST 3 : Vraie image de facture via PaddleOCR + FinancialReconciliator
# =============================================================================
print("\n" + "=" * 60)
print("TEST 3 : Vraie image via PaddleOCR -> Reconciliation")
print("=" * 60)

PDF_PATH = PROJECT_ROOT / "03_data" / "energy_invoices" / "fac_001_steg_vec.pdf"
IMAGE_PATH = None

try:
    if not PDF_PATH.exists():
        raise FileNotFoundError(str(PDF_PATH))
    # PaddleOCR attend une image : rendu de la 1re page du PDF dans un PNG temporaire
    fd, IMAGE_PATH = tempfile.mkstemp(suffix=".png", prefix="fac_001_")
    with os.fdopen(fd, "wb") as tmp:
        tmp.write(convert_pdf_to_image_bytes(str(PDF_PATH)))

    # Etape 1 : OCR avec PaddleOCR
    print("\n[1/3] Extraction OCR avec PaddleOCR...")
    ocr = PaddleOCREngine()
    ocr_rows = ocr.extract(IMAGE_PATH)

    # Etape 2 : Construction du DataFrame et extraction de la facture
    print("[2/3] Extraction des champs de la facture...")
    df = DataFrameBuilder.build(ocr_rows)
    extractor = InvoiceExtractor()
    invoice = extractor.extract(df, image_path=IMAGE_PATH)

    from dataclasses import asdict
    # Convert DocumentLineage fields into dictionary of values for FinancialReconciliator
    invoice_dict = {
        "invoice_number": invoice.invoice_number.value,
        "seller": invoice.seller.value,
        "invoice_date": invoice.invoice_date.value,
        "subtotal": invoice.subtotal.value,
        "tax": invoice.tax.value,
        "total": invoice.total.value,
        "table": {
            "rows": [
                {k: cell.value for k, cell in row.items()}
                for row in invoice.items
            ]
        }
    }
    print(f"  -> Facture extraite : N deg {invoice_dict.get('invoice_number')} | Total : {invoice_dict.get('total')}")

    # Afficher le tableau brut avant reconciliation
    table = invoice_dict.get("table") or {}
    rows = table.get("rows", []) if isinstance(table, dict) else []
    print(f"  -> {len(rows)} ligne(s) dans le tableau")

    # Etape 3 : Reconciliation financiere
    print("[3/3] Reconciliation mathematique...")
    reconciliator = FinancialReconciliator(tolerance=0.05)
    validated = reconciliator.reconcile_invoice(invoice_dict)

    print("\n[Alertes detectees]")
    if validated["validation_warnings"]:
        for w in validated["validation_warnings"]:
            print(f"  [WARNING] {w}")
    else:
        print("  Aucune erreur detectee !")

    print(f"\n[Resume] {validated['validation_summary']}")
    print(f"[Score de confiance] {validated['confidence_score'] * 100}%")

    # Sauvegarde du resultat dans le dossier temporaire systeme (jamais dans le repo)
    import json
    output_path = os.path.join(tempfile.gettempdir(), "invoice_result.json")
    with open(output_path, "w", encoding="utf-8") as f:
        json.dump(validated, f, indent=4, ensure_ascii=False)
    print(f"\n[Succes] Le resultat de la reconciliation a ete enregistre dans : {output_path}")

    validated_rows = validated.get("table", {}).get("rows", []) if isinstance(validated.get("table"), dict) else []
    if validated_rows:
        print(f"\n[{len(validated_rows)} lignes apres correction]")
        for i, row in enumerate(validated_rows, 1):
            desc_key = next((k for k in row if "desc" in k.lower() or "design" in k.lower()), None)
            amt_key = next((k for k in row if "amount" in k.lower() or "worth" in k.lower() or "montant" in k.lower()), None)
            desc = row.get(desc_key, "?") if desc_key else "?"
            amt = row.get(amt_key, "?") if amt_key else "?"
            print(f"  Ligne {i}: {str(desc)[:50]} | Montant: {amt}")

except FileNotFoundError:
    print(f"[ERREUR] Fichier introuvable : {PDF_PATH}")
    print("Verifiez le chemin du fichier et relancez le test.")
except Exception as e:
    import traceback
    print(f"[ERREUR] {e}")
    traceback.print_exc()
finally:
    if IMAGE_PATH:
        try:
            os.remove(IMAGE_PATH)
        except OSError:
            pass

