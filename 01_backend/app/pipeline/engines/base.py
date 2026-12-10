# File: backend/app/pipeline/engines/base.py
"""
Structures de données partagées par tous les pipelines d'extraction.
ExtractionResult est le contrat de sortie unifié.
"""
from dataclasses import dataclass, field
from typing import Any, Optional


@dataclass
class ExtractionResult:
    """Résultat unifié retourné par TOUT pipeline (PP-OCR).
    Le frontend et l'API utilisent cette structure pour la traçabilité complète."""

    # ── Traçabilité moteur ────────────────────────────────────────────────
    engine_used: str              # "ppocr"
    engine_used_label: str        # "PP-OCRv4 (PaddleOCR)"
    ocr_engine: str               # "PaddleOCR-Kaggle" | "PaddleOCR-Local"
    vlm_engine: Optional[str]     # toujours None (aucun VLM)
    endpoint_called: str          # URL réelle appelée

    # ── Performance ───────────────────────────────────────────────────────
    duration_ms: float            # Temps total du pipeline en millisecondes

    # ── Données extraites (schéma unifié) ─────────────────────────────────
    invoice_number: Optional[str] = None
    invoice_date: Optional[str] = None
    seller: Optional[str] = None
    client: Optional[str] = None
    iban: Optional[str] = None
    subtotal: Optional[float] = None
    tax: Optional[float] = None
    vat_rate: Optional[float] = None
    total: Optional[float] = None

    # ── Lignes produits ───────────────────────────────────────────────────
    items: list = field(default_factory=list)

    # ── Validation & Diagnostic ──────────────────────────────────────────
    confidence: float = 0.0
    validation_status: str = "en_attente"
    validation_summary: Optional[str] = None
    warnings: list = field(default_factory=list)
    financial_report: dict = field(default_factory=dict)
    field_confidences: dict = field(default_factory=dict)

    # ── Lineage interne (pour DB / consensus) ─────────────────────────────
    lineage: Any = None           # DocumentLineage
    raw_json: dict = field(default_factory=dict)
