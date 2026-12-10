import logging
from typing import Optional

from app.pipeline.tables.table_schema import TableSchema

logger = logging.getLogger(__name__)


class PPOCRTableExtractor:
    """
    Stub for PaddleOCR PP-Structure table extractor.
    Requires `paddlex[ocr]` which is not installed.
    Always returns None so the pipeline gracefully falls back
    to VisionTableExtractor or the heuristic extractor.
    """

    def __init__(self, use_gpu: bool = False):
        self.available = False
        logger.info("PPOCRTableExtractor: paddlex[ocr] not installed. Skipping.")

    def extract(self, image_path: str) -> Optional[TableSchema]:
        return None
