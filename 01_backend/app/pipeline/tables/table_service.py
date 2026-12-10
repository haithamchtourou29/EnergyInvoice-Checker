import threading
import logging
import pandas as pd
from typing import Optional

from app.pipeline.tables.table_extractor import TableExtractor
from app.pipeline.tables.table_schema import TableSchema
from app.pipeline.tables.vision_table_extractor import VisionTableExtractor
from app.pipeline.tables.ppocr_table_extractor import PPOCRTableExtractor

logger = logging.getLogger(__name__)

# ── Singleton TableService ───────────────────────────────────────────────────
_INSTANCE: Optional["TableService"] = None
_LOCK = threading.Lock()


def get_table_service() -> "TableService":
    global _INSTANCE
    if _INSTANCE is None:
        with _LOCK:
            if _INSTANCE is None:
                _INSTANCE = TableService()
    return _INSTANCE


class TableService:
    def __init__(self):
        self.heuristic_extractor = TableExtractor()
        self.vision_extractor    = VisionTableExtractor()
        self.ppocr_extractor     = PPOCRTableExtractor(use_gpu=False)

    def extract_table(self, df: pd.DataFrame, image_path: Optional[str] = None) -> TableSchema:
        """
        Dynamically extracts tables using the best available method.
        Priority:
        1. PPStructure (if installed and working)
        2. Vision (OpenCV) if physical grid lines exist
        3. Heuristic overlap as fallback
        """
        # Skip coûteux si DataFrame trop petit (pas de tableau probable)
        if len(df) < 4:
            return self.heuristic_extractor.extract(df)

        if image_path:
            logger.info("Attempting PPStructure extraction...")
            ppocr_table = self.ppocr_extractor.extract(image_path)
            if ppocr_table and len(ppocr_table.rows) > 0:
                logger.info("PPStructure table extraction successful.")
                return ppocr_table
                
            logger.info("Attempting Vision (OpenCV) extraction...")
            vision_table = self.vision_extractor.extract(df, image_path)
            return vision_table
            
        logger.info("No image path provided, using heuristic extractor.")
        return self.heuristic_extractor.extract(df)

    def extract_invoice_items(self, df: pd.DataFrame, image_path: Optional[str] = None) -> TableSchema:
        """
        Backwards-compatible wrapper that extracts invoice tables dynamically.
        """
        return self.extract_table(df, image_path)