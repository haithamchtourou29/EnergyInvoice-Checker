# File: backend/app/pipeline/engines/__init__.py
"""
Pipeline d'extraction PP-OCR (PaddleOCR).
"""
from app.pipeline.engines.base import ExtractionResult
from app.pipeline.engines.engine_router import EngineRouter

__all__ = ["ExtractionResult", "EngineRouter"]
