"""
Tests Phase 2 : Data Lineage, SourceVerifier, et Lineage Score
"""
import sys
import os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from app.pipeline.extraction.lineage import (
    SourceEvidence, FieldExtractionResult, DocumentLineage
)
from app.pipeline.validation.source_verifier import SourceVerifier
from dataclasses import asdict
import json


def test_source_verifier_found_exact():
    """Cas 1: Valeur trouvee textuellement dans l'OCR => FOUND_EXACT"""
    ocr_text = "Invoice No: INV-2024-001 Date: 15/06/2024 Total: 6204.19 DA Seller: ACME Corp"
    verifier = SourceVerifier(ocr_raw_text=ocr_text)
    
    field = FieldExtractionResult(
        value="INV-2024-001",
        confidence=0.90,
        source_engine="DeepSeek",
        extraction_status="FOUND_VLM"
    )
    result = verifier.verify_field(field)
    assert result.extraction_status == "FOUND_EXACT", f"Expected FOUND_EXACT, got {result.extraction_status}"
    print("  [PASS] Cas 1: FOUND_EXACT")


def test_source_verifier_found_vlm():
    """Cas 2: Valeur retournee par VLM mais absente du texte OCR => FOUND_VLM"""
    ocr_text = "Facture numero 2024 date 15 juin total 6204"
    verifier = SourceVerifier(ocr_raw_text=ocr_text)
    
    field = FieldExtractionResult(
        value="SARL El Baraka",
        confidence=0.92,
        source_engine="DeepSeek",
        extraction_status="FOUND_VLM"
    )
    result = verifier.verify_field(field)
    assert result.extraction_status == "FOUND_VLM", f"Expected FOUND_VLM, got {result.extraction_status}"
    print("  [PASS] Cas 2: FOUND_VLM")


def test_source_verifier_calculated():
    """Cas 3: Valeur calculee par le systeme => CALCULATED (preserve)"""
    ocr_text = "Total 1000 TVA 19%"
    verifier = SourceVerifier(ocr_raw_text=ocr_text)
    
    field = FieldExtractionResult(
        value=190.0,
        confidence=1.0,
        source_engine="FinancialReconciliator",
        extraction_status="CALCULATED"
    )
    result = verifier.verify_field(field)
    assert result.extraction_status == "CALCULATED", f"Expected CALCULATED, got {result.extraction_status}"
    print("  [PASS] Cas 3: CALCULATED")


def test_source_verifier_inferred():
    """Cas 4: Valeur a confiance moyenne, pas dans OCR => INFERRED"""
    ocr_text = "Facture simple sans details"
    verifier = SourceVerifier(ocr_raw_text=ocr_text)
    
    field = FieldExtractionResult(
        value="Entreprise XYZ",
        confidence=0.65,
        source_engine="DeepSeek",
        extraction_status="FOUND_VLM"
    )
    result = verifier.verify_field(field)
    assert result.extraction_status == "INFERRED", f"Expected INFERRED, got {result.extraction_status}"
    print("  [PASS] Cas 4: INFERRED")


def test_source_verifier_hallucination():
    """Cas 5: Valeur a faible confiance, introuvable => HALLUCINATION_SUSPECTED"""
    ocr_text = "Facture simple sans details"
    verifier = SourceVerifier(ocr_raw_text=ocr_text)
    
    field = FieldExtractionResult(
        value="Phantom Corp Ltd.",
        confidence=0.30,
        source_engine="DeepSeek",
        extraction_status="FOUND_VLM"
    )
    result = verifier.verify_field(field)
    assert result.extraction_status == "HALLUCINATION_SUSPECTED", f"Expected HALLUCINATION_SUSPECTED, got {result.extraction_status}"
    print("  [PASS] Cas 5: HALLUCINATION_SUSPECTED")


def test_lineage_score_perfect():
    """Cas 6: Facture parfaite avec tout FOUND_EXACT => lineage_score > 95"""
    ocr_text = "INV-001 15/06/2024 ACME 100.0 20.0 120.0 Item1"
    verifier = SourceVerifier(ocr_raw_text=ocr_text)
    
    lineage = DocumentLineage(
        invoice_number=FieldExtractionResult("INV-001", 0.95, "DeepSeek", "FOUND_VLM"),
        invoice_date=FieldExtractionResult("15/06/2024", 0.95, "DeepSeek", "FOUND_VLM"),
        seller=FieldExtractionResult("ACME", 0.95, "DeepSeek", "FOUND_VLM"),
        subtotal=FieldExtractionResult(100.0, 0.95, "DeepSeek", "FOUND_VLM"),
        tax=FieldExtractionResult(20.0, 0.95, "DeepSeek", "FOUND_VLM"),
        total=FieldExtractionResult(120.0, 0.95, "DeepSeek", "FOUND_VLM"),
        items=[
            {"desc": FieldExtractionResult("Item1", 0.90, "DeepSeek", "FOUND_VLM")}
        ]
    )
    
    result = verifier.verify_lineage(lineage)
    assert result.lineage_score >= 95.0, f"Expected lineage_score >= 95, got {result.lineage_score}"
    print(f"  [PASS] Cas 6: lineage_score = {result.lineage_score}")


def test_lineage_score_with_hallucination():
    """Cas 7: Lineage score chute avec une hallucination"""
    ocr_text = "INV-001 15/06/2024"
    verifier = SourceVerifier(ocr_raw_text=ocr_text)
    
    lineage = DocumentLineage(
        invoice_number=FieldExtractionResult("INV-001", 0.95, "DeepSeek", "FOUND_VLM"),
        invoice_date=FieldExtractionResult("15/06/2024", 0.95, "DeepSeek", "FOUND_VLM"),
        seller=FieldExtractionResult("Phantom Corp", 0.20, "DeepSeek", "FOUND_VLM"),
        subtotal=FieldExtractionResult(None, 0.0, "DeepSeek", "INFERRED"),
        tax=FieldExtractionResult(None, 0.0, "DeepSeek", "INFERRED"),
        total=FieldExtractionResult(None, 0.0, "DeepSeek", "INFERRED"),
    )
    
    result = verifier.verify_lineage(lineage)
    assert result.lineage_score < 95.0, f"Expected lineage_score < 95, got {result.lineage_score}"
    print(f"  [PASS] Cas 7: lineage_score avec hallucination = {result.lineage_score}")


def test_document_lineage_serialization():
    """Test que le DocumentLineage est serialisable en JSON pour la colonne JSONB"""
    lineage = DocumentLineage(
        invoice_number=FieldExtractionResult("INV-001", 0.95, "DeepSeek", "FOUND_EXACT"),
        invoice_date=FieldExtractionResult("15/06/2024", 0.90, "PaddleOCR", "FOUND_OCR"),
        seller=FieldExtractionResult("ACME", 0.85, "DeepSeek", "FOUND_VLM"),
        subtotal=FieldExtractionResult(100.0, 1.0, "FinancialReconciliator", "CALCULATED"),
        tax=FieldExtractionResult(19.0, 0.70, "DeepSeek", "INFERRED"),
        total=FieldExtractionResult(119.0, 0.95, "DeepSeek", "FOUND_EXACT"),
        items=[
            {
                "desc": FieldExtractionResult("Laptop HP", 0.95, "DeepSeek", "FOUND_EXACT"),
                "qty": FieldExtractionResult(2, 0.90, "PaddleOCR", "FOUND_OCR"),
                "price": FieldExtractionResult(50.0, 0.85, "DeepSeek", "FOUND_VLM"),
            }
        ]
    )
    
    json_str = json.dumps(asdict(lineage), default=str)
    parsed = json.loads(json_str)
    
    assert parsed["invoice_number"]["value"] == "INV-001"
    assert parsed["invoice_number"]["extraction_status"] == "FOUND_EXACT"
    assert parsed["items"][0]["desc"]["value"] == "Laptop HP"
    assert parsed["lineage_score"] == 100.0
    print("  [PASS] Serialization JSON (JSONB-ready)")


def test_numeric_ocr_match():
    """Test que le SourceVerifier detecte les montants numeriques dans l'OCR"""
    ocr_text = "Montant Total: 6,204.19 DA"
    verifier = SourceVerifier(ocr_raw_text=ocr_text)
    
    field = FieldExtractionResult(
        value=6204.19,
        confidence=0.90,
        source_engine="DeepSeek",
        extraction_status="FOUND_VLM"
    )
    result = verifier.verify_field(field)
    # La sequence numerique 620419 doit etre trouvee dans le texte OCR
    assert result.extraction_status == "FOUND_EXACT", f"Expected FOUND_EXACT for numeric match, got {result.extraction_status}"
    print("  [PASS] Match numerique OCR")


def run_all_tests():
    print("=" * 60)
    print("  TESTS PHASE 2 : DATA LINEAGE & SOURCE VERIFIER")
    print("=" * 60)
    
    tests = [
        test_source_verifier_found_exact,
        test_source_verifier_found_vlm,
        test_source_verifier_calculated,
        test_source_verifier_inferred,
        test_source_verifier_hallucination,
        test_lineage_score_perfect,
        test_lineage_score_with_hallucination,
        test_document_lineage_serialization,
        test_numeric_ocr_match,
    ]
    
    passed = 0
    failed = 0
    for test in tests:
        try:
            test()
            passed += 1
        except AssertionError as e:
            print(f"  [FAIL] {test.__name__}: {e}")
            failed += 1
        except Exception as e:
            print(f"  [ERROR] {test.__name__}: {e}")
            failed += 1
    
    print("=" * 60)
    print(f"  RESULTAT: {passed}/{passed+failed} tests reussis")
    if failed == 0:
        print("  TOUS LES TESTS SONT PASSES [OK]")
    else:
        print(f"  {failed} TEST(S) ECHOUE(S) [FAIL]")
    print("=" * 60)


if __name__ == "__main__":
    run_all_tests()
