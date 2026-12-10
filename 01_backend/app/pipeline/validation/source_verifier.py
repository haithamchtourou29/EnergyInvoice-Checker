import re
from typing import Dict, Any, List
from app.pipeline.extraction.lineage import FieldExtractionResult, DocumentLineage

class SourceVerifier:
    def __init__(self, ocr_raw_text: str, ocr_engine_name: str = "PaddleOCR"):
        self.ocr_raw_text = ocr_raw_text.lower() if ocr_raw_text else ""
        self.ocr_engine_name = ocr_engine_name
        self.status_weights = {
            "FOUND_EXACT": 100,
            "FOUND_OCR": 100,
            "FOUND_VLM": 90,
            "CALCULATED": 80,
            "INFERRED": 60,
            "RECONSTRUCTED": 50,
            "HALLUCINATION_SUSPECTED": 0
        }

    def verify_field(self, field: FieldExtractionResult) -> FieldExtractionResult:
        if field.value is None or str(field.value).strip() == "":
            return field
            
        # Ignore numeric 0 verification if strictly 0
        if isinstance(field.value, (int, float)) and field.value == 0:
            if field.extraction_status == "CALCULATED":
                return field
        
        str_val = str(field.value).lower().strip()
        
        # S'il a deja un statut precis (comme CALCULATED fait par le Reconciliator), on le garde, mais on peut auditer.
        if field.extraction_status in ["CALCULATED", "RECONSTRUCTED"]:
            return field

        # Verification contre l'OCR
        if str_val in self.ocr_raw_text:
            field.extraction_status = "FOUND_EXACT"
            field.confidence = max(field.confidence, 0.95)
        elif field.source_engine == self.ocr_engine_name:
            field.extraction_status = "FOUND_OCR"
        elif field.source_engine != self.ocr_engine_name:
            # S'il y a une legere variation (ex: separateurs de milliers absents dans OCR)
            numeric_val = re.sub(r"[^\d]", "", str_val)
            if numeric_val and len(numeric_val) > 2 and numeric_val in re.sub(r"[^\d]", "", self.ocr_raw_text):
                field.extraction_status = "FOUND_EXACT"
                field.confidence = 0.90
            elif field.confidence > 0.8:
                field.extraction_status = "FOUND_VLM"
            elif field.confidence > 0.5:
                field.extraction_status = "INFERRED"
            else:
                field.extraction_status = "HALLUCINATION_SUSPECTED"
                field.confidence = min(field.confidence, 0.3)
        else:
            field.extraction_status = "HALLUCINATION_SUSPECTED"
            
        return field

    def verify_lineage(self, lineage: DocumentLineage) -> DocumentLineage:
        # Verify scalar fields
        self.verify_field(lineage.invoice_number)
        self.verify_field(lineage.seller)
        self.verify_field(lineage.invoice_date)
        self.verify_field(lineage.subtotal)
        self.verify_field(lineage.tax)
        self.verify_field(lineage.total)
        
        # Verify line items
        for item in lineage.items:
            for key, field_result in item.items():
                self.verify_field(field_result)
                
        lineage.lineage_score = self.calculate_lineage_score(lineage)
        return lineage
        
    def calculate_lineage_score(self, lineage: DocumentLineage) -> float:
        total_weight = 0
        count = 0
        
        fields_to_check = [
            lineage.invoice_number, lineage.seller, lineage.invoice_date,
            lineage.subtotal, lineage.tax, lineage.total
        ]
        
        for f in fields_to_check:
            if f.value is not None:
                total_weight += self.status_weights.get(f.extraction_status, 0)
                count += 1
                
        for item in lineage.items:
            for key, f in item.items():
                if f.value is not None:
                    total_weight += self.status_weights.get(f.extraction_status, 0)
                    count += 1
                    
        return round(total_weight / count, 2) if count > 0 else 100.0
