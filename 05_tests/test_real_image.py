import sys
import io
import os
import tempfile
from pathlib import Path
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "01_backend"))

from app.pipeline.ocr.paddle_engine import PaddleOCREngine
from app.pipeline.dataframe.dataframe_builder import DataFrameBuilder
from app.pipeline.extraction.invoice_extractor import InvoiceExtractor
from app.pipeline.validation import FinancialReconciliator
from app.pipeline.pdf_converter import convert_pdf_to_image_bytes

PDF_PATH = PROJECT_ROOT / "03_data" / "energy_invoices" / "fac_001_steg_vec.pdf"

print("[1/3] OCR PaddleOCR en cours...")
# PaddleOCR attend une image : on rend la 1re page du PDF dans un PNG temporaire.
fd, IMAGE_PATH = tempfile.mkstemp(suffix=".png", prefix="fac_001_")
try:
    with os.fdopen(fd, "wb") as tmp:
        tmp.write(convert_pdf_to_image_bytes(str(PDF_PATH)))
    ocr = PaddleOCREngine()
    ocr_rows = ocr.extract(IMAGE_PATH)
finally:
    try:
        os.remove(IMAGE_PATH)
    except OSError:
        pass

print("[2/3] Extraction des champs de la facture...")
df = DataFrameBuilder.build(ocr_rows)
text = " ".join(df["text"].astype(str))
print("\n===== FULL OCR TEXT =====")
print(text)
print("=========================\n")

extractor = InvoiceExtractor()
invoice = extractor.extract(df)
from dataclasses import asdict
invoice_dict = asdict(invoice)

num = invoice_dict.get("invoice_number")
total = invoice_dict.get("total")
print("  -> N deg " + str(num) + " | Total : " + str(total))

table = invoice_dict.get("table") or {}
rows = table.get("rows", []) if isinstance(table, dict) else []
print("  -> " + str(len(rows)) + " ligne(s) dans le tableau")

if rows:
    print("\n  Apercu des lignes brutes :")
    for i, row in enumerate(rows[:5], 1):
        print("    Ligne " + str(i) + " : " + str(row))

print("\n[3/3] Reconciliation financiere...")
r = FinancialReconciliator(tolerance=0.05)
validated = r.reconcile_invoice(invoice_dict)

print("\n[Alertes detectees]")
warnings = validated["validation_warnings"]
if warnings:
    for w in warnings:
        print("  [WARNING] " + w)
else:
    print("  Aucune erreur detectee !")

print("\n[Resume] " + validated["validation_summary"])
print("[Score]  " + str(validated["confidence_score"] * 100) + "%")

vrows = validated.get("table", {}).get("rows", []) if isinstance(validated.get("table"), dict) else []
if vrows:
    print("\n[" + str(len(vrows)) + " lignes apres correction]")
    for i, row in enumerate(vrows, 1):
        dk = next((k for k in row if "desc" in k.lower() or "design" in k.lower()), None)
        ak = next((k for k in row if "amount" in k.lower() or "montant" in k.lower() or "worth" in k.lower()), None)
        d = str(row.get(dk, "?"))[:40] if dk else "?"
        a = row.get(ak, "?") if ak else "?"
        print("  Ligne " + str(i) + ": " + d + " | Montant: " + str(a))
