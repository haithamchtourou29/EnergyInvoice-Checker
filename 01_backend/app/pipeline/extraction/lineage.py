from dataclasses import dataclass, field
from typing import Any, List, Optional, Dict

@dataclass
class SourceEvidence:
    page_number: int
    raw_text: str
    confidence: float
    bounding_box: Optional[Dict[str, float]]
    engine_name: str

@dataclass
class FieldExtractionResult:
    value: Any
    confidence: float
    source_engine: str
    extraction_status: str
    evidence: List[SourceEvidence] = field(default_factory=list)

@dataclass
class DocumentLineage:
    invoice_number: FieldExtractionResult
    seller: FieldExtractionResult
    invoice_date: FieldExtractionResult
    subtotal: FieldExtractionResult
    tax: FieldExtractionResult
    total: FieldExtractionResult
    client: FieldExtractionResult = field(default_factory=lambda: FieldExtractionResult(value=None, confidence=0.0, source_engine="", extraction_status="NOT_FOUND"))
    iban: FieldExtractionResult = field(default_factory=lambda: FieldExtractionResult(value=None, confidence=0.0, source_engine="", extraction_status="NOT_FOUND"))
    vat_rate: FieldExtractionResult = field(default_factory=lambda: FieldExtractionResult(value=None, confidence=0.0, source_engine="", extraction_status="NOT_FOUND"))
    items: List[Dict[str, FieldExtractionResult]] = field(default_factory=list)
    lineage_score: float = 100.0
