import cv2
import numpy as np
import pandas as pd
from typing import List, Dict, Any, Tuple, Optional
import logging
import re

from app.pipeline.tables.table_schema import TableSchema, TableRowSchema, TableColumnSchema
from app.pipeline.tables.table_extractor import TableExtractor

logger = logging.getLogger(__name__)


class VisionTableExtractor:
    """
    Advanced table extractor using Computer Vision (OpenCV) to detect
    physical grid lines in scanned documents. Runs entirely on CPU.

    Strategy:
    1. Detect horizontal and vertical lines via morphological operations
    2. Find intersection points to build grid cells
    3. Map OCR words into the detected cells
    4. If no grid is found, fall back to the improved heuristic extractor
    """

    def __init__(self):
        self.heuristic_fallback = TableExtractor()

    def extract(self, df: pd.DataFrame, image_path: str = None) -> TableSchema:
        """
        Attempts grid-based extraction first, then falls back to heuristic.
        """
        if not image_path:
            logger.info("No image_path provided. Using heuristic extraction.")
            return self.heuristic_fallback.extract(df)

        try:
            grid_result = self._extract_with_grid(df, image_path)
            if grid_result and len(grid_result.rows) > 0:
                logger.info(f"Grid extraction successful: {len(grid_result.columns)} cols, {len(grid_result.rows)} rows")
                return grid_result
        except Exception as e:
            logger.warning(f"Grid extraction failed: {e}")

        logger.info("No grid detected. Using heuristic extraction.")
        return self.heuristic_fallback.extract(df)

    # =========================================================================
    #  STEP 1: Detect horizontal and vertical lines
    # =========================================================================

    def _detect_lines(self, gray: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
        """
        Detects horizontal and vertical lines using morphological operations.
        Returns binary masks: (horizontal_mask, vertical_mask)
        """
        # Adaptive threshold for varied lighting
        thresh = cv2.adaptiveThreshold(
            gray, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
            cv2.THRESH_BINARY_INV, 15, 9
        )

        h, w = gray.shape

        # Horizontal lines kernel: very wide, very thin
        hor_kernel_len = max(w // 30, 20)
        hor_kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (hor_kernel_len, 1))
        horizontal = cv2.erode(thresh, hor_kernel, iterations=2)
        horizontal = cv2.dilate(horizontal, hor_kernel, iterations=3)

        # Vertical lines kernel: very thin, very tall
        ver_kernel_len = max(h // 30, 20)
        ver_kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (1, ver_kernel_len))
        vertical = cv2.erode(thresh, ver_kernel, iterations=2)
        vertical = cv2.dilate(vertical, ver_kernel, iterations=3)

        return horizontal, vertical

    # =========================================================================
    #  STEP 2: Find grid intersections and build cells
    # =========================================================================

    def _find_grid_cells(
        self, horizontal: np.ndarray, vertical: np.ndarray, min_cells: int = 4
    ) -> Optional[List[Tuple[int, int, int, int]]]:
        """
        Finds rectangular cells from the intersection of horizontal and vertical lines.
        Returns list of (x, y, w, h) tuples, or None if no valid grid found.
        """
        # Combine masks to find intersections
        combined = cv2.addWeighted(vertical, 0.5, horizontal, 0.5, 0.0)
        _, combined = cv2.threshold(combined, 128, 255, cv2.THRESH_BINARY)

        # Find contours of the grid cells
        contours, hierarchy = cv2.findContours(
            combined, cv2.RETR_TREE, cv2.CHAIN_APPROX_SIMPLE
        )

        h_img, w_img = horizontal.shape

        cells = []
        for c in contours:
            x, y, w, h = cv2.boundingRect(c)
            # Filter: cells must be reasonably sized
            if (w > 25 and h > 12
                    and w < w_img * 0.90
                    and h < h_img * 0.90
                    and (w * h) > 500):
                cells.append((x, y, w, h))

        if len(cells) < min_cells:
            return None

        return cells

    # =========================================================================
    #  STEP 3: Cluster cells into rows
    # =========================================================================

    def _cluster_cells_into_rows(
        self, cells: List[Tuple[int, int, int, int]]
    ) -> List[List[Tuple[int, int, int, int]]]:
        """
        Groups cells into rows by their Y coordinate, then sorts each row by X.
        """
        cells_sorted = sorted(cells, key=lambda c: c[1])

        rows: List[List[Tuple[int, int, int, int]]] = []
        current_row: List[Tuple[int, int, int, int]] = []
        current_y = -1000

        for cell in cells_sorted:
            x, y, w, h = cell
            # Use the cell's midpoint Y for clustering
            mid_y = y + h / 2.0

            if not current_row:
                current_row = [cell]
                current_y = mid_y
            else:
                # Tolerance: cells in the same row should have similar Y
                avg_h = sum(c[3] for c in current_row) / len(current_row)
                tolerance = max(avg_h * 0.5, 15)
                if abs(mid_y - current_y) <= tolerance:
                    current_row.append(cell)
                    # Update running average Y
                    current_y = sum(c[1] + c[3] / 2.0 for c in current_row) / len(current_row)
                else:
                    rows.append(current_row)
                    current_row = [cell]
                    current_y = mid_y

        if current_row:
            rows.append(current_row)

        # Sort cells within each row by X (left to right)
        for row in rows:
            row.sort(key=lambda c: c[0])

        # Sort rows by average Y (top to bottom)
        rows.sort(key=lambda r: sum(c[1] for c in r) / len(r))

        return rows

    # =========================================================================
    #  STEP 4: Map OCR words into cells
    # =========================================================================

    def _map_words_to_cells(
        self,
        df: pd.DataFrame,
        grid_rows: List[List[Tuple[int, int, int, int]]]
    ) -> List[List[str]]:
        """
        Maps each OCR word from the DataFrame into the nearest grid cell
        using the word's bounding box center.
        Returns a 2D matrix of strings (rows × columns).
        """
        # Pre-parse all word positions
        words = []
        for _, row in df.iterrows():
            text = str(row.get("text", "")).strip()
            if not text:
                continue
            bbox = row.get("bbox")
            x_min, x_max, y_min, y_max = self.heuristic_fallback._parse_bbox(bbox)
            cx = (x_min + x_max) / 2.0
            cy = (y_min + y_max) / 2.0
            words.append({"text": text, "cx": cx, "cy": cy})

        # Build the text matrix
        matrix = []
        for row_cells in grid_rows:
            row_texts = []
            for (cx, cy, cw, ch) in row_cells:
                # Find all words whose center falls inside this cell
                cell_words = []
                for w in words:
                    if cx <= w["cx"] <= cx + cw and cy <= w["cy"] <= cy + ch:
                        cell_words.append(w)

                # Sort words left-to-right within the cell
                cell_words.sort(key=lambda w: w["cx"])
                joined = " ".join(w["text"] for w in cell_words)
                row_texts.append(joined)

            matrix.append(row_texts)

        return matrix

    # =========================================================================
    #  STEP 5: Convert matrix to TableSchema
    # =========================================================================

    def _matrix_to_schema(self, matrix: List[List[str]]) -> Optional[TableSchema]:
        """
        Converts the text matrix into a TableSchema.
        First non-empty row is treated as header.
        """
        # Remove completely empty rows
        matrix = [row for row in matrix if any(cell.strip() for cell in row)]

        if len(matrix) < 2:
            return None

        # Header is the first row
        header = matrix[0]
        columns = []
        for i, h in enumerate(header):
            name = h.strip()
            if not name:
                name = f"Col_{i}"
            columns.append(name)

        # Data rows
        rows = []
        for row_data in matrix[1:]:
            row_dict = {}
            for col_idx, col_name in enumerate(columns):
                val = row_data[col_idx].strip() if col_idx < len(row_data) else ""
                row_dict[col_name] = val

            # Only keep rows that have at least one non-empty value
            if any(v.strip() for v in row_dict.values()):
                rows.append(TableRowSchema(row_dict))

        if not rows:
            return None

        return TableSchema(columns=columns, rows=rows)

    # =========================================================================
    #  MAIN: Grid-based extraction
    # =========================================================================

    def _extract_with_grid(self, df: pd.DataFrame, image_path: str) -> Optional[TableSchema]:
        """
        Full pipeline: detect grid -> cluster rows -> map words -> build schema.
        """
        # Use numpy buffer to handle non-ASCII paths (e.g. accented characters on Windows)
        try:
            img_array = np.fromfile(image_path, dtype=np.uint8)
            img = cv2.imdecode(img_array, cv2.IMREAD_GRAYSCALE)
        except Exception:
            img = None

        if img is None:
            raise ValueError(f"Could not read image at {image_path}")

        # Step 1: Detect lines
        horizontal, vertical = self._detect_lines(img)

        # Step 2: Find grid cells
        cells = self._find_grid_cells(horizontal, vertical)
        if cells is None:
            logger.info("No sufficient grid cells detected.")
            return None

        logger.info(f"Detected {len(cells)} grid cells via OpenCV.")

        # Step 3: Cluster into rows
        grid_rows = self._cluster_cells_into_rows(cells)
        logger.info(f"Clustered into {len(grid_rows)} grid rows.")

        if len(grid_rows) < 2:
            return None

        # Validate: all rows should have roughly the same number of columns
        col_counts = [len(r) for r in grid_rows]
        expected_cols = max(set(col_counts), key=col_counts.count)  # mode
        # Keep only rows with the expected column count (± 1)
        grid_rows = [r for r in grid_rows if abs(len(r) - expected_cols) <= 1]

        if len(grid_rows) < 2:
            return None

        # Step 4: Map OCR words into cells
        matrix = self._map_words_to_cells(df, grid_rows)

        # Step 5: Convert to schema
        return self._matrix_to_schema(matrix)
