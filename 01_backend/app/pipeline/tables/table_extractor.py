# File: backend\app\pipeline\tables\table_extractor.py
import re
import pandas as pd
from typing import List, Dict, Any, Tuple
from app.pipeline.tables.table_schema import TableColumnSchema, TableRowSchema, TableSchema


class TableExtractor:

    def _parse_bbox(self, bbox: Any) -> Tuple[float, float, float, float]:
        """
        Parses a bounding box into min/max X and Y coordinates.
        Returns: (x_min, x_max, y_min, y_max)
        """
        if bbox is None:
            return 0.0, 0.0, 0.0, 0.0
        if isinstance(bbox, str):
            try:
                import json
                parsed = json.loads(bbox)
                if isinstance(parsed, list):
                    bbox = parsed
            except Exception:
                # Fallback regex search for numbers
                nums = [float(x) for x in re.findall(r"[-+]?\d*\.\d+|\d+", bbox)]
                if len(nums) >= 8:
                    xs = nums[0::2]
                    ys = nums[1::2]
                    return min(xs), max(xs), min(ys), max(ys)
                elif len(nums) >= 4:
                    return nums[0], nums[2], nums[1], nums[3]
                return 0.0, 0.0, 0.0, 0.0

        try:
            # Assuming bbox is list of points: [[x1,y1], [x2,y2], [x3,y3], [x4,y4]]
            xs = [point[0] for point in bbox]
            ys = [point[1] for point in bbox]
            return float(min(xs)), float(max(xs)), float(min(ys)), float(max(ys))
        except Exception:
            try:
                # flat list: [x1, y1, x2, y2, x3, y3, x4, y4]
                if len(bbox) >= 8:
                    xs = bbox[0::2]
                    ys = bbox[1::2]
                    return float(min(xs)), float(max(xs)), float(min(ys)), float(max(ys))
            except Exception:
                pass
        return 0.0, 0.0, 0.0, 0.0

    def get_x(self, bbox: Any) -> float:
        """Returns the horizontal center of the bounding box."""
        x_min, x_max, _, _ = self._parse_bbox(bbox)
        return (x_min + x_max) / 2.0

    def get_y(self, bbox: Any) -> float:
        """Returns the vertical center of the bounding box."""
        _, _, y_min, y_max = self._parse_bbox(bbox)
        return (y_min + y_max) / 2.0

    def build_rows(self, df: pd.DataFrame, overlap_threshold: float = 0.4) -> List[List[Dict[str, Any]]]:
        """
        Clusters OCR text boxes into horizontal lines (rows) based on vertical overlap.
        """
        cells = []
        for _, r in df.iterrows():
            text = str(r["text"]).strip()
            bbox = r.get("bbox")
            x_min, x_max, y_min, y_max = self._parse_bbox(bbox)
            if not text:
                continue
            cells.append({
                "text": text,
                "x_min": x_min,
                "x_max": x_max,
                "x_center": (x_min + x_max) / 2.0,
                "y_min": y_min,
                "y_max": y_max,
                "y_center": (y_min + y_max) / 2.0,
                "height": y_max - y_min,
                "bbox": bbox
            })

        # Sort cells primarily by vertical center
        cells.sort(key=lambda c: c["y_center"])

        clustered_rows: List[List[Dict[str, Any]]] = []
        for cell in cells:
            placed = False
            best_row_idx = -1
            best_overlap = -1.0

            # Find existing row with best Y-overlap
            for idx, row in enumerate(clustered_rows):
                row_y_min = min(c["y_min"] for c in row)
                row_y_max = max(c["y_max"] for c in row)

                # Intersection
                intersect_min = max(cell["y_min"], row_y_min)
                intersect_max = min(cell["y_max"], row_y_max)

                if intersect_min < intersect_max:
                    overlap = intersect_max - intersect_min
                    smaller_height = min(cell["height"], row_y_max - row_y_min)
                    ratio = overlap / smaller_height if smaller_height > 0 else 0.0
                    if ratio > best_overlap:
                        best_overlap = ratio
                        best_row_idx = idx

            if best_overlap >= overlap_threshold and best_row_idx != -1:
                clustered_rows[best_row_idx].append(cell)
                placed = True
            else:
                # Fallback: check if vertical center is very close to row's average center
                for idx, row in enumerate(clustered_rows):
                    avg_y_center = sum(c["y_center"] for c in row) / len(row)
                    if abs(cell["y_center"] - avg_y_center) < cell["height"] * 0.4:
                        clustered_rows[idx].append(cell)
                        placed = True
                        break

            if not placed:
                clustered_rows.append([cell])

        # Sort cells in each row from left to right (horizontal order)
        for row in clustered_rows:
            row.sort(key=lambda c: c["x_center"])

        # Sort all rows from top to bottom
        clustered_rows.sort(key=lambda r: sum(c["y_center"] for c in r) / len(r))

        return clustered_rows

    def detect_header_row(self, clustered_rows: List[List[Dict[str, Any]]]) -> Tuple[int, List[TableColumnSchema]]:
        """
        Detects the header row dynamically using keyword density and horizontal alignment scoring.
        """
        if not clustered_rows:
            return -1, []

        best_idx = -1
        best_score = -1.0
        best_columns: List[TableColumnSchema] = []

        # Mots-cles pour detecter les en-tetes (FR, EN, DE, ES, IT, PT, NL, PL, TR, RU, AR, ZH)
        desc_keywords = {
            # EN
            "item", "article", "code", "ref", "ref.", "desc", "description", "designation",
            "libelle", "particulars", "description of goods", "details", "product", "goods", "service", "label",
            # FR
            "désignation", "designation", "libellé", "libelle", "produit", "intitule", "intitulé",
            # DE
            "beschreibung", "bezeichnung", "artikel", "leistung", "position",
            # ES
            "descripcion", "descripción", "concepto", "articulo", "artículo",
            # IT
            "descrizione", "articolo", "prodotto",
            # PT
            "descricao", "descrição", "mercadoria",
            # NL
            "omschrijving", "dienst",
            # PL
            "opis", "towar", "usluga",
            # TR
            "aciklama", "açıklama", "mal",
            # RU
            "наименование", "товар", "услуга",
            # AR
            "البيان", "الوصف", "التعيين", "المادة", "الرمز", "الصنف",
            # ZH
            "描述", "商品", "项目",
        }

        numeric_keywords = {
            # EN
            "qty", "qte", "quantity", "quantite", "price", "prix", "p.u", "pu", "unit", "unite",
            "net", "amount", "montant", "total", "tax", "tva", "vat", "rate", "taux", "worth",
            "subtotal", "sous-total", "gross", "brut", "delivered qty", "u.m", "um", "each",
            # DE
            "menge", "anzahl", "preis", "einzelpreis", "betrag", "steuer", "mwst", "ust", "gesamt", "brutto",
            # ES
            "cantidad", "precio", "importe", "iva", "total",
            # IT
            "quantita", "quantità", "prezzo", "importo", "iva",
            # PT
            "quantidade", "preco", "preço", "valor", "iva",
            # NL
            "aantal", "prijs", "bedrag", "btw",
            # PL
            "ilosc", "ilość", "cena", "wartosc", "wartość", "vat",
            # TR
            "miktar", "fiyat", "tutar", "kdv",
            # RU
            "количество", "цена", "сумма", "ндс",
            # AR
            "الكمية", "السعر", "المبلغ", "المجموع", "الاجمالي", "الضريبة", "السعر الوحدوي", "العدد",
            # ZH
            "数量", "单价", "金额", "税", "合计",
        }

        # Ensemble global de tous les mots-cles d'en-tete
        header_keywords = desc_keywords.union(numeric_keywords).union({
            "no", "no.", "num", "n°", "date", "operation", "debit", "credit", "balance", "solde", "الرقم",
            "nr", "lp", "pos", "position", "件番", "番号",
        })

        for idx, row in enumerate(clustered_rows):
            # Une en-tete de tableau doit avoir au moins 2 cellules
            if len(row) < 2:
                continue

            keyword_matches = 0
            has_desc = False
            has_numeric = False

            for cell in row:
                t = cell["text"].strip().lower()
                clean_t = re.sub(r"[^\w\s%\[\]]", "", t).strip()
                
                # Verification de l'appartenance aux familles de mots-cles
                is_match = False
                if clean_t in header_keywords or any(kw in clean_t for kw in header_keywords):
                    keyword_matches += 1
                    is_match = True
                
                if clean_t in desc_keywords or any(kw in clean_t for kw in desc_keywords):
                    has_desc = True
                if clean_t in numeric_keywords or any(kw in clean_t for kw in numeric_keywords):
                    has_numeric = True

            # REGLE DE VALIDATION FORTE :
            # Une vraie en-tete de facture doit au moins contenir une colonne descriptive 
            # (Article, Designation, etc.) ET une colonne numerique (Prix, Qty, Montant).
            # Sinon, c'est probablement un bloc client ou vendeur (ex: Date + Facture).
            if not (has_desc and has_numeric):
                continue

            # Alignment score with subsequent rows (up to 5 rows below)
            alignment_score = 0
            subsequent_rows = clustered_rows[idx + 1:idx + 6]
            if subsequent_rows:
                for sub_row in subsequent_rows:
                    for sub_cell in sub_row:
                        aligned = False
                        for h_cell in row:
                            tol = max(25.0, (h_cell["x_max"] - h_cell["x_min"]) * 0.3)
                            if (h_cell["x_min"] - tol) <= sub_cell["x_center"] <= (h_cell["x_max"] + tol):
                                aligned = True
                                break
                        if aligned:
                            alignment_score += 1

            # Calculate total score
            score = (keyword_matches * 20.0) + alignment_score + (len(row) * 4.0)

            if score > best_score:
                best_score = score
                best_idx = idx

        if best_idx != -1:
            header_row = clustered_rows[best_idx]
            columns = []
            for cell in header_row:
                columns.append(TableColumnSchema(
                    name=cell["text"].strip(),
                    x_center=cell["x_center"],
                    x_start=cell["x_min"],
                    x_end=cell["x_max"]
                ))
            return best_idx, columns

        return -1, []

    def detect_columns(self, header_row: List[Dict[str, Any]]) -> List[TableColumnSchema]:
        """
        Builds column schemas from the cells of the header row.
        """
        columns = []
        for cell in header_row:
            columns.append(TableColumnSchema(
                name=cell["text"].strip(),
                x_center=cell["x_center"],
                x_start=cell["x_min"],
                x_end=cell["x_max"]
            ))
        return columns

    def map_cells_to_columns(self, row_cells: List[Dict[str, Any]], columns: List[TableColumnSchema]) -> Dict[str, str]:
        """
        Maps cells of a row to the closest columns using horizontal distance.
        Joins horizontally split text cells, and splits horizontally merged cells.
        """
        mapped: Dict[str, List[Dict[str, Any]]] = {col.name: [] for col in columns}

        # 1. Decoupage des cellules fusionnees (ex: "36 392,13 72 784,25")
        expanded_cells = []
        for cell in row_cells:
            text = cell["text"].strip()
            # Recherche des nombres decimaux bien distincts (avec separateurs de milliers)
            matches = re.findall(r"\d[\d\s]*[,.]\d{2}", text)
            if len(matches) >= 2:
                n = len(matches)
                total_width = cell["x_max"] - cell["x_min"]
                cell_width = total_width / n
                for i, match_text in enumerate(matches):
                    x_min_i = cell["x_min"] + i * cell_width
                    x_max_i = cell["x_min"] + (i + 1) * cell_width
                    expanded_cells.append({
                        "text": match_text.strip(),
                        "x_min": x_min_i,
                        "x_max": x_max_i,
                        "x_center": (x_min_i + x_max_i) / 2.0,
                        "y_min": cell["y_min"],
                        "y_max": cell["y_max"],
                        "y_center": cell["y_center"],
                        "height": cell["height"]
                    })
            else:
                expanded_cells.append(cell)

        for cell in expanded_cells:
            best_col = None
            min_dist = float("inf")
            for col in columns:
                dist = abs(cell["x_center"] - col.x_center)

                # Bias for cells falling inside the column's horizontal span
                if col.x_start <= cell["x_center"] <= col.x_end:
                    dist = dist * 0.1
                elif cell["x_min"] <= col.x_center <= cell["x_max"]:
                    dist = dist * 0.1

                if dist < min_dist:
                    min_dist = dist
                    best_col = col

            if best_col:
                mapped[best_col.name].append(cell)

        result = {}
        for col_name, cells in mapped.items():
            if cells:
                # Merge horizontally split cells by sorting left-to-right
                cells.sort(key=lambda c: c["x_center"])
                result[col_name] = " ".join(c["text"] for c in cells)
            else:
                result[col_name] = ""
        return result

    def is_footer_row(self, row_cells: List[Dict[str, Any]]) -> bool:
        """
        Identifies if a row is a table footer (total / summary lines).
        """
        footer_keywords = {
            "total", "summary", "grand total", "net worth", "montant total", "subtotal", "sous-total",
            "montant net ht", "montant ht", "montant ttc", "net a payer", "net à payer",
            "balance due", "amount due", "net amount", "tva total", "montant tva", "montant taxe",
            "page", "signature"
        }
        tax_summary_pat = re.compile(r"^(?:tva|vat|taxe)\s*(?:\([^)]*\))?\s*:", re.IGNORECASE)
        # Correspondance sur mots entiers : évite les faux positifs par sous-chaîne
        # (ex. "Pompage Electricite" contient "page" -> ligne prise à tort pour un pied).
        footer_pat = re.compile(
            r"\b(?:" + "|".join(re.escape(k) for k in sorted(footer_keywords, key=len, reverse=True)) + r")\b"
        )
        for cell in row_cells:
            t = cell["text"].strip().lower()
            if tax_summary_pat.match(t):
                return True
            clean_t = re.sub(r"[^\w\s]", "", t).strip()
            if footer_pat.search(clean_t):
                # A footer row usually has fewer cells than columns, or explicitly contains footer words
                return True
        return False

    def merge_header_continuation(self, mapped_rows: List[Dict[str, str]], columns: List[TableColumnSchema]) -> List[Dict[str, str]]:
        """
        Merges header title text split across multiple lines into column names.
        """
        if not mapped_rows:
            return mapped_rows

        first_row = mapped_rows[0]
        key_keywords = {
            "qty", "qte", "quantity", "quantite", "price", "prix", "pu", "amount", "worth", "total",
            "debit", "credit", "balance", "solde", "date", "no", "id", "um", "unit", "vat", "tva", "%",
            "gross", "net"
        }

        # Check if the first row has alphabetic text in key/numeric columns but NO digits
        has_key_text = False
        has_key_digits = False

        for col in columns:
            val = first_row.get(col.name, "").strip()
            if val:
                name_lower = col.name.lower()
                if any(kk in name_lower for kk in key_keywords):
                    has_key_text = True
                    if any(c.isdigit() for c in val):
                        has_key_digits = True

        if has_key_text and not has_key_digits:
            # It's a header continuation row. Merge it!
            for col in columns:
                val = first_row.get(col.name, "").strip()
                if val:
                    col.name = f"{col.name} {val}".strip()

            # Remove this row
            mapped_rows.pop(0)

            # Re-map remaining rows' keys to match updated column names
            new_mapped_rows = []
            for row in mapped_rows:
                new_row = {}
                for col in columns:
                    # Match the old column key (which is a prefix of the new column name)
                    old_key = col.name
                    for k in row:
                        if col.name.startswith(k):
                            old_key = k
                            break
                    new_row[col.name] = row.get(old_key, "")
                new_mapped_rows.append(new_row)
            return new_mapped_rows

        return mapped_rows

    def consolidate_rows(self, mapped_rows: List[Dict[str, str]], columns: List[TableColumnSchema]) -> List[Dict[str, str]]:
        """
        Consolidates multi-line descriptions into the previous row when key fields are empty.
        Supports French, English, and Arabic headers, and normalizes accents.
        """
        if not mapped_rows:
            return []

        desc_keywords = {
            "desc", "detail", "item", "article", "libelle", "designation", "operation", "particulars", 
            "produit", "product", "البيان", "الوصف", "التعيين", "المادة"
        }
        
        key_keywords = {
            "qty", "qte", "quantity", "quantite", "price", "prix", "pu", "unit", "unite", 
            "amount", "montant", "total", "tax", "tva", "vat", "rate", "taux", "worth", "gross", "brut", 
            "debit", "credit", "balance", "solde", "date", "no", "id", "um", "%",
            "الكمية", "السعر", "المبلغ", "المجموع", "الاجمالي", "الضريبة", "العدد"
        }

        def clean_text(text: str) -> str:
            t = text.lower()
            t = re.sub(r"[éèêë]", "e", t)
            t = re.sub(r"[àâä]", "a", t)
            t = re.sub(r"[ùûü]", "u", t)
            t = re.sub(r"[îï]", "i", t)
            t = re.sub(r"[ôö]", "o", t)
            t = re.sub(r"[ç]", "c", t)
            return re.sub(r"[^\w\s%]", "", t).strip()

        desc_cols = []
        key_cols = []
        for col in columns:
            name_cleaned = clean_text(col.name)
            if any(dk in name_cleaned for dk in desc_keywords):
                desc_cols.append(col.name)
            elif any(kk in name_cleaned for kk in key_keywords):
                key_cols.append(col.name)
            else:
                desc_cols.append(col.name)

        if not desc_cols:
            return mapped_rows

        consolidated: List[Dict[str, str]] = []
        for row in mapped_rows:
            is_continuation = False
            if consolidated:
                # Continuation if we have text in description columns, but no text in key columns
                has_desc_content = any(row.get(col_name, "").strip() != "" for col_name in desc_cols)
                has_key_content = any(row.get(col_name, "").strip() != "" for col_name in key_cols)

                if has_desc_content and not has_key_content:
                    is_continuation = True

            if is_continuation:
                last_row = consolidated[-1]
                for col_name in desc_cols:
                    val = row.get(col_name, "").strip()
                    if val:
                        if last_row.get(col_name):
                            last_row[col_name] = last_row[col_name] + " " + val
                        else:
                            last_row[col_name] = val
            else:
                consolidated.append(row)

        return consolidated

    def validate_and_clean_table(self, columns: List[TableColumnSchema], rows: List[Dict[str, str]]) -> Tuple[List[str], List[Dict[str, str]]]:
        """
        Filters empty columns/rows, deduplicates consecutive rows, and cleans up OCR noise.
        """
        # 1. Filter out completely empty rows (or rows without alphanumeric chars)
        non_empty_rows = []
        for r in rows:
            has_content = False
            for k, v in r.items():
                cleaned_v = re.sub(r"[^\w\s]", "", v).strip()
                if cleaned_v:
                    has_content = True
                    break
            if has_content:
                non_empty_rows.append(r)

        # 2. Clean corrupted cells (OCR noise like '|', '_', '~', etc.)
        for r in non_empty_rows:
            for k, v in r.items():
                val = v.strip()
                if val and not any(c.isalnum() for c in val):
                    # Keep currency/percent symbols, discard noise
                    if val not in ("%", "$", "€", "£"):
                        r[k] = ""

        # 3. Discard adjacent identical duplicate rows
        dedup_rows: List[Dict[str, str]] = []
        for r in non_empty_rows:
            if not dedup_rows:
                dedup_rows.append(r)
            else:
                is_dup = all(r.get(col) == dedup_rows[-1].get(col) for col in r)
                if not is_dup:
                    dedup_rows.append(r)

        # 4. Remove completely empty columns
        active_column_names = []
        for col in columns:
            col_has_content = any(r.get(col.name, "").strip() != "" for r in dedup_rows)
            if col_has_content:
                active_column_names.append(col.name)

        # Build final rows with only active columns
        final_rows = []
        for r in dedup_rows:
            final_rows.append({col: r.get(col, "") for col in active_column_names})

        return active_column_names, final_rows

    def extract(self, df: pd.DataFrame) -> TableSchema:
        """
        Extracts the table from the OCR DataFrame.
        """
        if df.empty:
            return TableSchema(columns=[], rows=[])

        # Step 1: Cluster OCR cells into physical rows
        clustered_rows = self.build_rows(df)

        # Step 2: Detect the header row and its columns
        header_idx, columns = self.detect_header_row(clustered_rows)
        if header_idx == -1 or not columns:
            return TableSchema(columns=[], rows=[])

        # Step 3: Extract and map rows below the header
        mapped_rows = []
        for idx in range(header_idx + 1, len(clustered_rows)):
            row_cells = clustered_rows[idx]

            # Stop extraction if a footer row is encountered
            if self.is_footer_row(row_cells):
                break

            mapped_row = self.map_cells_to_columns(row_cells, columns)
            mapped_rows.append(mapped_row)

        # Step 4: Merge header continuation if first row contains only words in key columns
        mapped_rows = self.merge_header_continuation(mapped_rows, columns)

        # Step 5: Consolidate multi-line description rows
        consolidated = self.consolidate_rows(mapped_rows, columns)

        # Step 6: Validate and clean the table
        final_columns, final_rows = self.validate_and_clean_table(columns, consolidated)

        # Step 7: Construct Pydantic output
        rows_pydantic = [TableRowSchema(r) for r in final_rows]

        return TableSchema(columns=final_columns, rows=rows_pydantic)