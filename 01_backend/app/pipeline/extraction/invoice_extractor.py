"""
InvoiceExtractor v2.0 — Extracteur PP-OCR enrichi.

Intègre :
  - TableClassifier : sépare PRODUCTS_TABLE / VAT_TABLE / BANK_TABLE
  - SummaryExtractor : extrait subtotal/vat/total depuis le bloc Summary
  - Regex multilingues (7 langues : EN, FR, AR, DE, ES, IT, PT)
  - Support RTL arabe
"""
import logging
import re
from typing import Optional

from pydantic import BaseModel

from app.pipeline.tables.table_schema import TableSchema
from app.pipeline.tables.table_service import TableService, get_table_service
from app.pipeline.tables.table_classifier import TableClassifier, TableType
from app.pipeline.extraction.summary_extractor import SummaryExtractor
from app.pipeline.extraction.lineage import DocumentLineage, FieldExtractionResult, SourceEvidence

logger = logging.getLogger(__name__)


class InvoiceSchema(BaseModel):
    pass  # Obsolete but kept for backwards compatibility in type hinting if needed


class InvoiceExtractor:

    def __init__(self):
        self.summary_extractor = SummaryExtractor()
        self.table_classifier = TableClassifier()

    def extract_from_path(self, image_path: str) -> DocumentLineage:
        """Runs PaddleOCR locally on the image and extracts data."""
        from app.pipeline.ocr.paddle_engine import PaddleOCREngine
        from app.pipeline.dataframe.dataframe_builder import DataFrameBuilder
        ocr_engine = PaddleOCREngine()
        ocr_rows = ocr_engine.extract(image_path)
        df = DataFrameBuilder.build(ocr_rows)
        return self.extract(df, image_path=image_path)

    def extract_from_rows(self, ocr_rows: list, image_path: str = None) -> DocumentLineage:
        """
        Extrait les données depuis des ocr_rows déjà calculés.
        ÉVITE tout re-lancement de PaddleOCR.
        """
        from app.pipeline.dataframe.dataframe_builder import DataFrameBuilder
        df = DataFrameBuilder.build(ocr_rows)
        return self.extract(df, image_path=image_path)

    def extract(self, df, image_path: str = None) -> DocumentLineage:
        text = " ".join(df["text"].astype(str)) if "text" in df.columns else ""
        table_service = get_table_service()
        table_data = table_service.extract_table(df, image_path=image_path)

        # Helper pour construire un FieldExtractionResult depuis l'OCR local
        def make_field(val, confidence: float = 0.85) -> FieldExtractionResult:
            if val is not None:
                return FieldExtractionResult(
                    value=val,
                    confidence=confidence,
                    source_engine="PaddleOCR",
                    extraction_status="FOUND_OCR"
                )
            return FieldExtractionResult(
                value=None, confidence=0.0,
                source_engine="PaddleOCR",
                extraction_status="INFERRED"
            )

        # ═════════════════════════════════════════════════════════════
        # CLASSIFICATION DES TABLEAUX
        # ═════════════════════════════════════════════════════════════
        rows = table_data.rows if table_data else []
        product_rows = []
        vat_table_rows = []

        if rows and table_data:
            # Préparer les données pour la classification
            headers = []
            if hasattr(table_data, 'columns') and table_data.columns:
                headers = [
                    col.name if hasattr(col, 'name') else str(col)
                    for col in table_data.columns
                ]

            # Convertir les rows en dicts
            row_dicts = []
            for row in rows:
                if isinstance(row, dict):
                    row_dicts.append(row)
                elif hasattr(row, "model_dump"):
                    row_dicts.append(row.model_dump())
                else:
                    row_dicts.append({})

            # Classification
            classification = self.table_classifier.classify(headers, row_dicts)
            logger.info(f"[INVOICE] Table classifiée: {classification.table_type.value} "
                        f"(conf={classification.confidence:.2f}, rows={len(row_dicts)})")

            if classification.table_type == TableType.PRODUCTS_TABLE:
                product_rows = row_dicts
            elif classification.table_type == TableType.VAT_TABLE:
                vat_table_rows = row_dicts
                # Si c'est une VAT table, pas de product rows
                product_rows = []
            else:
                # En cas de doute, traiter comme des produits (fallback)
                product_rows = row_dicts
        else:
            # Pas de table_data → construire row_dicts vide
            product_rows = []
            for row in rows:
                if isinstance(row, dict):
                    product_rows.append(row)
                elif hasattr(row, "model_dump"):
                    product_rows.append(row.model_dump())

        # ═════════════════════════════════════════════════════════════
        # BUILD LINE ITEMS LINEAGE (seulement les PRODUCT rows)
        # ═════════════════════════════════════════════════════════════
        lineage_items = []
        for row_dict in product_rows:
            item_lineage = {}
            for k, v in row_dict.items():
                item_lineage[str(k)] = make_field(v)
            lineage_items.append(item_lineage)

        # ═════════════════════════════════════════════════════════════
        # EXTRACTION SUMMARY (subtotal, vat, vat_rate, total)
        # Phase 1 : SummaryExtractor spécialisé (DataFrame OCR)
        # Phase 2 : Regex fallback sur le texte brut
        # ═════════════════════════════════════════════════════════════
        summary_data = self.summary_extractor.extract(df, image_path=image_path)

        subtotal_val = None
        tax_val = None
        vat_rate_val = None
        total_val = None
        subtotal_conf = 0.85
        tax_conf = 0.85
        vat_rate_conf = 0.85
        total_conf = 0.85

        if summary_data and summary_data.detection_confidence >= 0.3:
            logger.info(
                f"[INVOICE] SummaryExtractor: subtotal={summary_data.subtotal_ht}, "
                f"vat={summary_data.vat_amount}, vat_rate={summary_data.vat_rate}, "
                f"total={summary_data.total_ttc}, conf={summary_data.detection_confidence:.2f}"
            )
            subtotal_val = summary_data.subtotal_ht
            tax_val = summary_data.vat_amount
            vat_rate_val = summary_data.vat_rate
            total_val = summary_data.total_ttc
            subtotal_conf = min(0.95, 0.80 + summary_data.detection_confidence * 0.15)
            tax_conf = subtotal_conf
            vat_rate_conf = subtotal_conf
            total_conf = subtotal_conf

        # Fallback regex si SummaryExtractor n'a pas trouvé certains champs
        if subtotal_val is None:
            subtotal_val = self.extract_subtotal(text)
        if tax_val is None:
            tax_val = self.extract_tax(text)
        if total_val is None:
            total_val = self.extract_total(text)

        # Calcul à partir des lignes produits (items)
        calc_subtotal_from_items = 0.0
        if product_rows:
            for r in product_rows:
                if isinstance(r, dict):
                    raw_v = (r.get("net_amount") or r.get("amount") or r.get("net_worth") or
                             r.get("montant_ht") or r.get("total_ht") or r.get("net"))
                    if raw_v is not None:
                        try:
                            s = str(raw_v).replace(",", ".").replace(" ", "")
                            calc_subtotal_from_items += float(re.sub(r"[^\d.]", "", s))
                        except (ValueError, TypeError):
                            pass

        calc_subtotal_from_items = round(calc_subtotal_from_items, 2)

        # Fallback si subtotal absent mais items présents
        if subtotal_val is None and calc_subtotal_from_items > 0:
            subtotal_val = calc_subtotal_from_items
            subtotal_conf = 0.80
            logger.info(f"[INVOICE] SUBTOTAL CALCULATED FROM LINES: {subtotal_val}")

        if tax_val is None and total_val is not None and subtotal_val is not None:
            try:
                tot_n = float(str(total_val).replace(",", ".").replace(" ", ""))
                sub_n = float(str(subtotal_val).replace(",", ".").replace(" ", ""))
                if tot_n > sub_n:
                    tax_val = round(tot_n - sub_n, 2)
                    tax_conf = 0.80
                    logger.info(f"[INVOICE] VAT CALCULATED (total - subtotal): {tax_val}")
            except (ValueError, TypeError):
                pass

        if total_val is None and subtotal_val is not None and tax_val is not None:
            try:
                sub_n = float(str(subtotal_val).replace(",", ".").replace(" ", ""))
                tax_n = float(str(tax_val).replace(",", ".").replace(" ", ""))
                total_val = round(sub_n + tax_n, 2)
                total_conf = 0.80
                logger.info(f"[INVOICE] TOTAL CALCULATED (subtotal + vat): {total_val}")
            except (ValueError, TypeError):
                pass

        # ═════════════════════════════════════════════════════════════
        # FINANCIAL RECONCILIATION REPORT (Items vs Summary)
        # ═════════════════════════════════════════════════════════════
        subtotal_summary_num = float(subtotal_val) if subtotal_val is not None else None
        items_subtotal_num = calc_subtotal_from_items if calc_subtotal_from_items > 0 else None

        diff = None
        is_valid = True
        coherence_score = 1.0

        if subtotal_summary_num is not None and items_subtotal_num is not None:
            diff = round(abs(subtotal_summary_num - items_subtotal_num), 2)
            is_valid = diff <= 0.05
            coherence_score = 1.0 if is_valid else max(0.0, round(1.0 - diff / subtotal_summary_num, 4))
        elif subtotal_summary_num is None and items_subtotal_num is None:
            is_valid = False
            coherence_score = 0.0

        fin_report = {
            "subtotal_from_items": items_subtotal_num,
            "subtotal_from_summary": subtotal_summary_num,
            "difference": diff,
            "valid": is_valid,
            "coherence_score": coherence_score,
        }
        logger.info(f"[FINANCIAL-RECONCILIATION-REPORT] {fin_report}")

        return DocumentLineage(
            invoice_number=make_field(self.extract_invoice_number(text)),
            invoice_date=make_field(self.extract_date(text)),
            seller=make_field(self.extract_seller(df)),
            client=make_field(self.extract_client(df)),
            iban=make_field(self.extract_iban(text)),
            subtotal=make_field(subtotal_val, confidence=subtotal_conf),
            tax=make_field(tax_val, confidence=tax_conf),
            vat_rate=make_field(vat_rate_val, confidence=vat_rate_conf),
            total=make_field(total_val, confidence=total_conf),
            items=lineage_items
        )

    # ═══════════════════════════════════════════════════════════════════
    # EXTRACTEURS DE CHAMPS (regex multilingues enrichis)
    # ═══════════════════════════════════════════════════════════════════

    def extract_invoice_number(self, text):
        patterns = [
            # EN
            r"Invoice\s*no[:\s]*([A-Z0-9\-/\\]+)",
            r"Invoice\s*number[:\s]*([A-Z0-9\-/\\]+)",
            r"Invoice\s*#[:\s]*([A-Z0-9\-/\\]+)",
            r"Inv[.\s]*no[:\s]*([A-Z0-9\-/\\]+)",
            # FR
            r"Facture\s*(?:N°|no|n)[:\s]*([A-Z0-9\-/\\]+)",
            r"(?:N°|n°|n)\s*facture[:\s]*([A-Z0-9\-/\\]+)",
            r"Numéro\s*de\s*facture[:\s]*([A-Z0-9\-/\\]+)",
            # Devis / Quotes
            r"(?:Devis|DEVIS|Quote)\s*(?:commercial)?\s*(?:N°|no|n°|n|N|numéro|num|#)[:\s]+([A-Z0-9\-/\\]+)",
            # Format explicite de référence (ex: DV-2026-0003, INV-2024-001)
            r"\b[A-Z]{2,4}-\d{4}-\d{3,5}\b",
            # N° isolé strict avec word boundary (ne matche pas IBAN:)
            r"\b(?:N°|n°|Nº|N°\.|No\.)[:\s]*([A-Z0-9\-/\\]+)",
            # AR
            r"فاتورة\s*رقم[:\s]*([A-Z0-9\-/\\]+)",
            r"الفاتورة\s*[:\s]*([A-Z0-9\-/\\]+)",
            r"رقم الفاتورة\s*[:\s]*([A-Z0-9\-/\\]+)",
            r"رقم\s*الفاتورة\s*[:\s]*([A-Z0-9\-/\\]+)",
            # DE
            r"Rechnungsnummer[:\s]*([A-Z0-9\-/\\]+)",
            r"Rechnung\s*Nr[.:\s]*([A-Z0-9\-/\\]+)",
            # ES
            r"(?:Factura|Nº\s*factura)[:\s]*([A-Z0-9\-/\\]+)",
            # IT
            r"(?:Fattura|N°?\s*fattura)[:\s]*([A-Z0-9\-/\\]+)",
            # PT
            r"(?:Fatura|Nº\s*fatura)[:\s]*([A-Z0-9\-/\\]+)",
        ]
        for pattern in patterns:
            match = re.search(pattern, text, re.IGNORECASE)
            if match:
                res = match.group(1) if match.groups() else match.group(0)
                # Ignore generic false positives
                if res.strip().lower() not in ("commercial", "proforma", "date", "client"):
                    return res.strip()
        return None

    def extract_date(self, text):
        patterns = [
            r"\b\d{2}/\d{2}/\d{4}\b",        # DD/MM/YYYY
            r"\b\d{2}-\d{2}-\d{4}\b",        # DD-MM-YYYY
            r"\b\d{4}-\d{2}-\d{2}\b",        # YYYY-MM-DD (ISO)
            r"\b\d{2}\.\d{2}\.\d{4}\b",      # DD.MM.YYYY (DE)
            r"\b\d{1,2}\s+\w+\s+\d{4}\b",    # 1 January 2024
        ]
        for pattern in patterns:
            match = re.search(pattern, text)
            if match:
                return match.group(0)
        return None

    def extract_iban(self, text):
        match = re.search(r"\b[A-Z]{2}[0-9]{2}[A-Z0-9]{10,30}\b", text)
        if match:
            return match.group(0)
        return None

    def extract_total(self, text):
        """Extract total TTC / Gross worth / Grand total."""
        patterns = [
            # EN — specific "grand/gross/total" first
            r"(?:Grand\s*Total|Gross\s*worth|Total\s*Due|Amount\s*Due|Invoice\s*Total|Balance\s*Due|Total\s*to\s*pay|Payable\s*amount)[\s:]*([\d\s]+[,.]\d{2,3})",
            # FR
            r"(?:Total\s*TTC|Montant\s*TTC|Net\s*à\s*payer|Montant\s*à\s*payer|Total\s*général)[\s:]*([\d\s]+[,.]\d{2,3})",
            # AR (RTL: montant avant le label)
            r"([\d\s]+[,.]\d{2,3})\s*(?:المبلغ الإجمالي|المبلغ الاجمالي|الإجمالي|المبلغ المستحق)",
            # DE
            r"(?:Gesamtbetrag|Rechnungsbetrag|Zu\s*zahlen)[\s:]*([\d\s]+[,.]\d{2,3})",
            # ES
            r"(?:Total\s*a\s*pagar|Importe\s*total|Total\s*factura)[\s:]*([\d\s]+[,.]\d{2,3})",
            # IT
            r"(?:Totale\s*fattura|Da\s*pagare|Importo\s*totale)[\s:]*([\d\s]+[,.]\d{2,3})",
            # Générique "Total" (plus risqué, en dernier)
            r"(?:Total|Montant|Montant\s*Total)[\s:]*([\d\s]+[,.]\d{2,3})",
        ]
        for pattern in patterns:
            match = re.search(pattern, text, re.IGNORECASE)
            if match:
                return match.group(1).strip()
        # Dernier recours : le dernier montant du document
        amounts = re.findall(r"\d[\d\s]*[,.]\d{2,3}", text)
        if amounts:
            return amounts[-1].strip()
        return None

    def extract_subtotal(self, text):
        """Extract Net worth subtotal (before VAT) — enrichi multilingue."""
        patterns = [
            # EN — spécifiques d'abord
            r"(?:Net\s*worth|Net\s*total|Net\s*amount|Subtotal|Sub[\s-]*total|Taxable\s*amount|Amount\s*before\s*VAT)[:\s]*([\d\s]+[,.]\d{2,3})",
            # FR
            r"(?:Total\s*(?:Brut|Net)?\s*HT|Montant\s*HT|Total\s*HT|Sous[\s-]*total|Total\s*hors\s*taxe|Base\s*HT)[:\s]*([\d\s]+[,.]\d{2,3})",
            # AR (RTL)
            r"([\d\s]+[,.]\d{2,3})\s*(?:المبلغ الصافي|المجموع قبل الضريبة|صافي|الصافي)",
            # DE
            r"(?:Nettobetrag|Zwischensumme|Summe\s*netto)[:\s]*([\d\s]+[,.]\d{2,3})",
            # ES
            r"(?:Base\s*imponible|Subtotal|Importe\s*neto)[:\s]*([\d\s]+[,.]\d{2,3})",
            # IT
            r"(?:Imponibile|Subtotale|Totale\s*netto)[:\s]*([\d\s]+[,.]\d{2,3})",
            # PT
            r"(?:Valor\s*líquido|Base\s*tributável|Subtotal)[:\s]*([\d\s]+[,.]\d{2,3})",
        ]
        for p in patterns:
            m = re.search(p, text, re.IGNORECASE)
            if m:
                return m.group(1).strip()
        return None

    def extract_tax(self, text):
        """Extract VAT / tax amount — enrichi multilingue."""
        patterns = [
            # EN — spécifiques
            r"(?:VAT\s*amount|Tax\s*amount|Total\s*VAT|Total\s*tax|Sales\s*tax)[:\s]+([\d\s]+[,.]\d{2,3})",
            r"(?:VAT|Tax)[:\s]+([\d\s]+[,.]\d{2,3})",
            # FR
            r"(?:TVA\s*(?:\([^)]*\))?|Montant\s*TVA|Montant\s*taxe|Total\s*TVA|TVA)[:\s]*([\d\s]+[,.]\d{2,3})",
            # AR (RTL)
            r"([\d\s]+[,.]\d{2,3})\s*(?:الضريبة|ضريبة القيمة المضافة|مبلغ الضريبة)",
            # DE
            r"(?:MwSt|Mehrwertsteuer|Umsatzsteuer|Steuerbetrag)[:\s]*([\d\s]+[,.]\d{2,3})",
            # ES
            r"(?:IVA|Impuesto|Importe\s*IVA|Total\s*IVA)[:\s]*([\d\s]+[,.]\d{2,3})",
            # IT
            r"(?:IVA|Imposta|Importo\s*IVA|Totale\s*IVA)[:\s]*([\d\s]+[,.]\d{2,3})",
            # PT
            r"(?:IVA|Imposto|Valor\s*IVA|Total\s*IVA)[:\s]*([\d\s]+[,.]\d{2,3})",
        ]
        for p in patterns:
            m = re.search(p, text, re.IGNORECASE)
            if m:
                return m.group(1).strip()
        return None

    # ═══════════════════════════════════════════════════════════════════
    # EXTRACTEURS SELLER / CLIENT (positionnels)
    # ═══════════════════════════════════════════════════════════════════

    def get_x_coord(self, bbox):
        if bbox is None:
            return None
        if isinstance(bbox, str):
            match = re.search(r"\d+", bbox)
            return int(match.group(0)) if match else None
        try:
            return int(bbox[0][0])
        except Exception:
            try:
                return int(bbox[0])
            except Exception:
                return None

    def extract_seller(self, df):
        if "text" not in df.columns:
            return None
        pattern = r"^(?:Seller|Vendeur|Fournisseur|Émetteur|SARL|ش ذ م م|Lieferant|Proveedor|Fornitore)\b"
        seller_row = df[df["text"].str.contains(pattern, case=False, na=False)]
        if not seller_row.empty:
            first_row_text = seller_row.iloc[0]["text"]
            inline_match = re.search(r"^(?:Seller|Vendeur|Fournisseur|Émetteur|SARL|ش ذ م م|Lieferant|Proveedor|Fornitore)\b[:\-\s\u00a0]*([^:\-\s\u00a0].*)$", first_row_text, re.IGNORECASE)
            if inline_match and inline_match.group(1).strip():
                val = inline_match.group(1).strip()
                if re.search(r"[A-Z0-9a-z]", val):
                    return val

            seller_idx = seller_row.index[0]
            seller_x = self.get_x_coord(seller_row.iloc[0].get("bbox"))
            if seller_x is None:
                seller_x = 50
            for idx in range(seller_idx + 1, min(seller_idx + 6, len(df))):
                row = df.iloc[idx]
                text_val = row["text"].strip()
                if not re.search(r"[A-Z0-9a-z]", text_val) or text_val.lower() in ("vendeur", "seller", "client", "buyer", "customer", "fournisseur"):
                    continue
                x_coord = self.get_x_coord(row.get("bbox"))
                if x_coord is None:
                    continue
                if abs(x_coord - seller_x) < 150:
                    return text_val

        # Fallback 1: Mention "Direction <Nom>" ou "Société <Nom>"
        for _, r in df.iterrows():
            t = str(r.get("text", "")).strip()
            dir_m = re.search(r"^(?:Direction|Société|Societe|Ste|ETS)\s+([A-Za-zÀ-ÿ0-9\s\-]+)", t, re.IGNORECASE)
            if dir_m:
                candidate = dir_m.group(1).strip()
                if re.search(r"[A-Za-z0-9]", candidate):
                    return candidate

        # Fallback 2 (prioritaire avant heuristique générique) : En-tête "<Fournisseur> - FACTURE..." ou "<Fournisseur> | INVOICE..."
        for _, r in df.head(5).iterrows():
            t = str(r.get("text", "")).strip()
            m_hdr = re.match(
                r"^([A-Za-zÀ-ÿ0-9&\s.\-]{2,40}?)\s*[-–—|:]\s*(?:FACTURE|INVOICE)\b",
                t,
                re.IGNORECASE,
            )
            if m_hdr:
                cand = m_hdr.group(1).strip()
                if re.search(r"[A-Za-z0-9]", cand):
                    return cand

        # Fallback 3: Texte en en-tête haut-gauche (y < 120, x < 250) qui n'est pas un titre/champ de document
        ignore_field_prefix = re.compile(
            r"^(?:date|client|buyer|customer|iban|bic|rib|tel|tél|fax|email|e-mail|adresse|address|matricule|mf|rc|n°|num(?:éro|ero)?)\b",
            re.IGNORECASE,
        )
        top_candidates = []
        for _, r in df.iterrows():
            t = str(r.get("text", "")).strip()
            if not t or len(t) < 3:
                continue
            if any(kw in t.lower() for kw in ["devis", "facture", "invoice", "quote", "bon de commande", "reçu"]):
                continue
            if ignore_field_prefix.match(t):
                continue
            bbox = r.get("bbox")
            try:
                if isinstance(bbox, list):
                    y_min = min(pt[1] for pt in bbox)
                    x_min = min(pt[0] for pt in bbox)
                    if y_min < 120 and x_min < 250:
                        top_candidates.append((y_min, t))
            except Exception:
                pass
        if top_candidates:
            top_candidates.sort(key=lambda x: x[0])
            return top_candidates[0][1]

        return None

    def extract_client(self, df):
        if "text" not in df.columns:
            return None
        pattern = r"^(?:Client|Buyer|Customer|Bill\s*To|Doit|Destinataire|الزبون|العميل|المدين|Kunde|Cliente)\b"
        client_row = df[df["text"].str.contains(pattern, case=False, na=False)]
        if client_row.empty:
            return None

        first_row_text = client_row.iloc[0]["text"]
        inline_match = re.search(r"^(?:Client|Buyer|Customer|Bill\s*To|Doit|Destinataire|الزبون|العميل|المدين|Kunde|Cliente)\b[:\-\s\u00a0]*([^:\-\s\u00a0].*)$", first_row_text, re.IGNORECASE)
        val = inline_match.group(1).strip() if inline_match else ""

        # Ignorer si la valeur capturée n'est qu'un label d'en-tête (ex: "/ DESTINATAIRE")
        cleaned_val = re.sub(r"^[\s/:\-]+", "", val).strip()
        ignore_labels = ("destinataire", "facturation", "livraison", "client", "buyer", "customer", "adresse", "nom")
        if cleaned_val.lower() in ignore_labels or not re.search(r"[A-Za-z0-9]", cleaned_val):
            val = ""

        if val and re.search(r"[A-Z0-9a-z]", val):
            return val

        client_idx = client_row.index[0]
        client_x = self.get_x_coord(client_row.iloc[0].get("bbox"))
        if client_x is None:
            client_x = 800
        for idx in range(client_idx + 1, min(client_idx + 6, len(df))):
            row = df.iloc[idx]
            text_val = row["text"].strip()
            if not re.search(r"[A-Z0-9a-z]", text_val):
                continue
            # Ignorer les lignes de métadonnées secondaires
            if any(kw in text_val.lower() for kw in ("matricule", "adresse", "tél", "tel", "mf", "rc", "client", "destinataire", "vendeur")):
                continue
            x_coord = self.get_x_coord(row.get("bbox"))
            if x_coord is not None and abs(x_coord - client_x) > 300:
                continue
            return text_val
        return None