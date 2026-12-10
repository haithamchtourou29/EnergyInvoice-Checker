# File: backend/app/pipeline/engines/engine_router.py
"""
Routeur central — retourne le pipeline d'extraction PP-OCR.
Aucune logique métier ici, uniquement du routage strict.
"""
import logging

logger = logging.getLogger(__name__)


class EngineRouter:
    """Sélectionne le pipeline d'extraction (seul moteur : PP-OCRv4)."""

    @staticmethod
    def get_pipeline(engine_type: str = "ppocr"):
        """
        Retourne le pipeline PP-OCR.

        Args:
            engine_type: "ppocr"

        Raises:
            ValueError si engine_type inconnu
        """
        if engine_type == "ppocr":
            from app.pipeline.engines.ppocr_pipeline import PPOCRPipeline
            logger.info("[ENGINE-ROUTER] Moteur sélectionné: PP-OCRv4")
            return PPOCRPipeline()

        raise ValueError(
            f"Moteur inconnu: '{engine_type}'. Moteur disponible: 'ppocr'"
        )
