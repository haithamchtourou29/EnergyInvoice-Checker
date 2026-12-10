"""
SummaryExtractor — Détecte et extrait le bloc SUMMARY / Totaux / Récapitulatif
depuis les lignes OCR brutes d'une facture.

Supporte 7 langues : FR, EN, AR, DE, ES, IT, PT.
Supporte RTL (arabe).
Indépendant de la position du bloc dans le document.

Usage :
    extractor = SummaryExtractor()
    result = extractor.extract(df)   # df = DataFrame OCR avec colonnes text, bbox
"""
import logging
import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)


# ═══════════════════════════════════════════════════════════════════════
# STRUCTURES DE DONNÉES
# ═══════════════════════════════════════════════════════════════════════

@dataclass
class SummaryData:
    """Résultat d'extraction du bloc Summary/Totaux."""
    subtotal_ht: Optional[float] = None
    vat_rate: Optional[float] = None
    vat_amount: Optional[float] = None
    total_ttc: Optional[float] = None
    currency: Optional[str] = None
    detection_confidence: float = 0.0
    source_region: str = "UNKNOWN"     # BOTTOM, RIGHT_COLUMN, INLINE
    raw_pairs: Dict[str, str] = field(default_factory=dict)  # label → valeur brute


# ═══════════════════════════════════════════════════════════════════════
# DICTIONNAIRES MULTILINGUES
# ═══════════════════════════════════════════════════════════════════════

# Ancres qui signalent le début d'un bloc SUMMARY
SUMMARY_ANCHORS = {
    "en": ["summary", "totals", "total summary", "financial summary",
           "vat summary", "invoice totals", "amount due", "subtotal", "sub-total",
           "net worth", "net total", "net amount"],
    "fr": ["récapitulatif", "résumé", "synthèse", "total ht", "totaux",
           "sous-total", "sous total", "montant total", "récapitulatif tva",
           "montant ht", "base ht", "hors taxe"],
    "ar": ["الملخص", "المجموع", "الإجمالي", "خلاصة", "ملخص الفاتورة",
           "إجمالي الفاتورة", "المبلغ الصافي", "صافي"],
    "de": ["zusammenfassung", "gesamtbetrag", "summen", "mwst-zusammenfassung", "zwischensumme", "nettobetrag"],
    "es": ["resumen", "totales", "resumen iva", "subtotal", "base imponible"],
    "it": ["riepilogo", "totali", "riepilogo iva", "subtotale", "imponibile"],
    "pt": ["resumo", "totais", "resumo iva", "subtotal", "valor líquido"],
}

# Mots-clés pour identifier le sous-total (HT / Net)
SUBTOTAL_KEYWORDS = {
    "en": ["net worth", "net total", "net amount", "subtotal", "sub-total",
           "sub total", "total net", "amount before vat", "taxable amount"],
    "fr": ["montant ht", "total ht", "total brut ht", "total net ht", "total brut", "total net",
           "sous-total", "sous total", "montant net", "base ht", "total hors taxe", "montant hors taxe", "net ht", "brut ht"],
    "ar": ["المبلغ الصافي", "المجموع قبل الضريبة", "صافي", "الصافي",
           "المبلغ بدون ضريبة"],
    "de": ["nettobetrag", "zwischensumme", "netto", "summe netto"],
    "es": ["base imponible", "subtotal", "neto", "importe neto"],
    "it": ["imponibile", "subtotale", "netto", "totale netto"],
    "pt": ["subtotal", "valor líquido", "base tributável"],
}

# Mots-clés pour identifier le montant TVA
VAT_AMOUNT_KEYWORDS = {
    "en": ["vat amount", "vat", "tax amount", "tax", "sales tax",
           "vat total", "total vat", "total tax"],
    "fr": ["montant tva", "tva", "taxe", "montant taxe", "total tva", "timbre fiscal"],
    "ar": ["الضريبة", "ضريبة القيمة المضافة", "مبلغ الضريبة", "رسم"],
    "de": ["mwst", "mehrwertsteuer", "umsatzsteuer", "steuerbetrag"],
    "es": ["iva", "impuesto", "importe iva", "total iva"],
    "it": ["iva", "imposta", "importo iva", "totale iva"],
    "pt": ["iva", "imposto", "valor iva", "total iva"],
}

# Mots-clés pour identifier le taux TVA (%)
VAT_RATE_KEYWORDS = {
    "en": ["vat rate", "vat %", "tax rate", "rate"],
    "fr": ["taux tva", "taux", "taux de taxe", "% tva"],
    "ar": ["نسبة الضريبة", "معدل الضريبة", "نسبة"],
    "de": ["mwst-satz", "steuersatz"],
    "es": ["tipo iva", "tipo impositivo", "% iva"],
    "it": ["aliquota iva", "aliquota"],
    "pt": ["taxa iva", "alíquota"],
}

# Mots-clés pour identifier le total TTC (Gross)
TOTAL_KEYWORDS = {
    "en": ["total", "grand total", "gross total", "gross worth", "total due",
           "amount due", "total amount", "invoice total", "balance due",
           "total to pay", "payable amount"],
    "fr": ["total ttc", "montant total", "total", "net à payer",
           "montant à payer", "montant ttc", "total général"],
    "ar": ["المبلغ الإجمالي", "الإجمالي", "المجموع الكلي", "المبلغ المستحق",
           "إجمالي الفاتورة"],
    "de": ["gesamtbetrag", "bruttobetrag", "gesamt", "rechnungsbetrag",
           "zu zahlen"],
    "es": ["total", "importe total", "total a pagar", "total factura"],
    "it": ["totale", "importo totale", "totale fattura", "da pagare"],
    "pt": ["total", "valor total", "total a pagar", "total da fatura"],
}

# Symboles monétaires
CURRENCY_SYMBOLS = {
    "€": "EUR", "£": "GBP", "$": "USD", "¥": "JPY",
    "CHF": "CHF", "د.ت": "TND", "DT": "TND", "TND": "TND",
    "د.م": "MAD", "د.ج": "DZD", "DA": "DZD", "DZD": "DZD",
    "ر.س": "SAR", "د.إ": "AED",
}


def _flatten_keywords(keyword_dict: Dict[str, List[str]]) -> List[str]:
    """Aplatit un dictionnaire de mots-clés en liste unique, triée par longueur décroissante."""
    flat = []
    for keywords in keyword_dict.values():
        flat.extend(keywords)
    # Plus long d'abord → matching plus précis
    return sorted(set(flat), key=len, reverse=True)


# Listes aplaties pour usage rapide
ALL_SUBTOTAL_KW = _flatten_keywords(SUBTOTAL_KEYWORDS)
ALL_VAT_AMOUNT_KW = _flatten_keywords(VAT_AMOUNT_KEYWORDS)
ALL_VAT_RATE_KW = _flatten_keywords(VAT_RATE_KEYWORDS)
ALL_TOTAL_KW = _flatten_keywords(TOTAL_KEYWORDS)
ALL_SUMMARY_ANCHORS = _flatten_keywords(SUMMARY_ANCHORS)


# ═══════════════════════════════════════════════════════════════════════
# EXTRACTEUR PRINCIPAL
# ═══════════════════════════════════════════════════════════════════════

class SummaryExtractor:
    """
    Détecte et extrait le bloc SUMMARY / Totaux d'une facture à partir
    du DataFrame OCR (text + bbox).

    Algorithme en 3 phases :
      1. Chercher une ancre SUMMARY → scanner les lignes voisines (±200px)
      2. Si pas d'ancre → scanner toutes les lignes pour label:montant
      3. Détecter le taux TVA et la devise
    """

    # Regex pour capturer un montant décimal (FR: 1 234,56 / EN: 1,234.56 / TN: 5000.000)
    AMOUNT_RE = re.compile(
        r"(?<![\d%])([\-]?\d{1,3}(?:[\s\u00a0.,]\d{3})*(?:[.,]\d{2,3})|[\-]?\d+[.,]\d{2,3})\b"
    )

    # Regex pour capturer un pourcentage
    RATE_RE = re.compile(
        r"(\d{1,2}(?:[.,]\d{1,2})?)\s*%"
    )

    def __init__(self, vertical_proximity_px: float = 250.0):
        self.vertical_proximity_px = vertical_proximity_px

    def extract(self, df, image_path: str = None) -> SummaryData:
        """
        Point d'entrée principal.

        Args:
            df: DataFrame avec colonnes ['text', 'bbox']
            image_path: (optionnel) chemin de l'image pour debug

        Returns:
            SummaryData contenant subtotal, vat, total et métadonnées
        """
        if df is None or df.empty or "text" not in df.columns:
            return SummaryData(detection_confidence=0.0)

        # Construire la liste structurée des lignes OCR
        lines = self._build_lines(df)
        if not lines:
            return SummaryData(detection_confidence=0.0)

        # Phase 1 : Chercher un bloc SUMMARY ancré
        summary = self._extract_from_anchor(lines)
        if summary and summary.detection_confidence >= 0.6:
            logger.info(f"[SUMMARY] Bloc SUMMARY détecté via ancre (conf={summary.detection_confidence:.2f})")
            return summary

        # Phase 2 : Scan global label:montant
        summary = self._extract_from_full_scan(lines)
        if summary and summary.detection_confidence >= 0.3:
            logger.info(f"[SUMMARY] Summary détecté via scan global (conf={summary.detection_confidence:.2f})")
            return summary

        logger.warning("[SUMMARY] Aucun bloc Summary détecté")
        return SummaryData(detection_confidence=0.0)

    # ───────────────────────────────────────────────────────────────────
    # Construction des lignes structurées
    # ───────────────────────────────────────────────────────────────────

    def _build_lines(self, df) -> List[Dict[str, Any]]:
        """
        Transforme le DataFrame OCR en liste de dicts structurés.
        Fusionne les boîtes sur la même ligne horizontale (|y1 - y2| <= 15px)
        triées par X pour former des lignes complètes "Label Valeur".
        """
        raw_boxes = []
        for _, row in df.iterrows():
            text = str(row.get("text", "")).strip()
            if not text:
                continue
            bbox = row.get("bbox")
            y_center = self._get_y_center(bbox)
            x_center = self._get_x_center(bbox)
            raw_boxes.append({
                "text": text,
                "y_center": y_center,
                "x_center": x_center,
                "bbox": bbox,
            })

        if not raw_boxes:
            return []

        # Trier par position Y
        raw_boxes.sort(key=lambda l: l["y_center"])

        # Grouper les boîtes sur la même ligne (bande Y <= 15px)
        grouped_lines = []
        current_group = [raw_boxes[0]]

        for box in raw_boxes[1:]:
            if abs(box["y_center"] - current_group[0]["y_center"]) <= 15.0:
                current_group.append(box)
            else:
                grouped_lines.append(current_group)
                current_group = [box]
        if current_group:
            grouped_lines.append(current_group)

        lines = []
        for grp in grouped_lines:
            # Trier par position X (de gauche à droite)
            grp.sort(key=lambda b: b["x_center"])
            merged_text = " ".join(b["text"] for b in grp)
            avg_y = sum(b["y_center"] for b in grp) / len(grp)
            avg_x = sum(b["x_center"] for b in grp) / len(grp)
            lines.append({
                "text": merged_text,
                "y_center": avg_y,
                "x_center": avg_x,
                "bbox": grp[0]["bbox"],
                "raw_boxes": grp,
            })
            # Inclure aussi chaque boîte individuelle au cas où
            for b in grp:
                if b["text"] != merged_text:
                    lines.append(b)

        return lines

    def _get_y_center(self, bbox) -> float:
        """Extrait le centre vertical d'une bbox."""
        coords = self._parse_bbox_coords(bbox)
        if coords:
            return (coords[2] + coords[3]) / 2.0  # (y_min + y_max) / 2
        return 0.0

    def _get_x_center(self, bbox) -> float:
        """Extrait le centre horizontal d'une bbox."""
        coords = self._parse_bbox_coords(bbox)
        if coords:
            return (coords[0] + coords[1]) / 2.0  # (x_min + x_max) / 2
        return 0.0

    def _parse_bbox_coords(self, bbox) -> Optional[Tuple[float, float, float, float]]:
        """Parse une bbox → (x_min, x_max, y_min, y_max)."""
        if bbox is None:
            return None
        if isinstance(bbox, str):
            import json
            try:
                bbox = json.loads(bbox)
            except Exception:
                nums = [float(x) for x in re.findall(r"[-+]?\d*\.?\d+", bbox)]
                if len(nums) >= 8:
                    xs, ys = nums[0::2], nums[1::2]
                    return min(xs), max(xs), min(ys), max(ys)
                elif len(nums) >= 4:
                    return nums[0], nums[2], nums[1], nums[3]
                return None
        try:
            xs = [p[0] for p in bbox]
            ys = [p[1] for p in bbox]
            return float(min(xs)), float(max(xs)), float(min(ys)), float(max(ys))
        except Exception:
            return None

    # ───────────────────────────────────────────────────────────────────
    # Phase 1 : Extraction via ancre SUMMARY
    # ───────────────────────────────────────────────────────────────────

    def _extract_from_anchor(self, lines: List[Dict]) -> Optional[SummaryData]:
        """Cherche une ligne ancre (SUMMARY/TOTALS/etc.) et scanne les voisines."""
        anchor_idx = None
        for idx, line in enumerate(lines):
            text_lower = line["text"].lower().strip()
            for anchor in ALL_SUMMARY_ANCHORS:
                if anchor in text_lower:
                    anchor_idx = idx
                    break
            if anchor_idx is not None:
                break

        if anchor_idx is None:
            return None

        logger.info(f"[SUMMARY] SUMMARY TABLE FOUND via anchor '{lines[anchor_idx]['text']}'")
        anchor_y = lines[anchor_idx]["y_center"]

        # Collecter toutes les lignes proches (±vertical_proximity_px)
        nearby_lines = []
        for line in lines:
            if abs(line["y_center"] - anchor_y) <= self.vertical_proximity_px:
                nearby_lines.append(line)

        # Aussi inclure les lignes APRÈS l'ancre (le summary est souvent en dessous)
        for line in lines[anchor_idx:]:
            if line["y_center"] - anchor_y <= self.vertical_proximity_px * 1.5:
                if line not in nearby_lines:
                    nearby_lines.append(line)

        return self._parse_summary_lines(nearby_lines, source_region="BOTTOM")

    # ───────────────────────────────────────────────────────────────────
    # Phase 2 : Scan global
    # ───────────────────────────────────────────────────────────────────

    def _extract_from_full_scan(self, lines: List[Dict]) -> Optional[SummaryData]:
        """Scanne TOUTES les lignes pour trouver des paires label:montant."""
        logger.info("[SUMMARY] SUMMARY TABLE FOUND via full document scan")
        return self._parse_summary_lines(lines, source_region="FULL_DOCUMENT")

    # ───────────────────────────────────────────────────────────────────
    # Parseur de lignes Summary
    # ───────────────────────────────────────────────────────────────────

    def _parse_summary_lines(self, lines: List[Dict], source_region: str) -> Optional[SummaryData]:
        """
        Parse un ensemble de lignes OCR pour en extraire subtotal, vat, total.

        Stratégie:
          Passe 0 (PRIORITÉ ABSOLUE): pré-scan de toutes les lignes pour détecter
                                       un triplet N1 + N2 = N3 (subtotal + vat = total).
                                       Si trouvé, court-circuite tout label matching.
          Passe 1: extraction label:montant ligne par ligne.
          Passe 2: reconstitution mathématique si partielle.
        """
        subtotal = None
        vat_amount = None
        vat_rate = None
        total = None
        currency = None
        raw_pairs = {}
        confidence_hits = 0

        combined_text = " ".join(l["text"] for l in lines)
        currency = self._detect_currency(combined_text)

        # ── PASSE 0 : PRÉ-SCAN PRIORITAIRE pour triplet N1+N2=N3 ─────────────
        pre_scan_rate = None
        for line in lines:
            text = line["text"]
            all_amounts = [self._parse_number(m.group(1)) for m in self.AMOUNT_RE.finditer(text)]
            all_amounts = [a for a in all_amounts if a is not None and a > 0]
            if len(all_amounts) >= 3:
                for i in range(len(all_amounts) - 2):
                    n1, n2, n3 = all_amounts[i], all_amounts[i+1], all_amounts[i+2]
                    if n1 > 0 and n2 > 0 and n3 > 0 and abs((n1 + n2) - n3) <= max(0.05, n3 * 0.001):
                        subtotal = n1
                        vat_amount = n2
                        total = n3
                        confidence_hits = 3
                        rate_match = self.RATE_RE.search(text)
                        if rate_match:
                            try:
                                pre_scan_rate = float(rate_match.group(1).replace(",", "."))
                            except ValueError:
                                pass
                        logger.info(
                            f"[SUMMARY] PRE-SCAN TRIPLE: subtotal={n1}, vat={n2}, total={n3} "
                            f"from '{text}'"
                        )
                        break
            if subtotal is not None:
                break   # Triple trouvé → arrêter le pré-scan

        if subtotal is not None:
            # Triple détecté → pas besoin de la passe label
            vat_rate = pre_scan_rate
        else:
            # ── PASSE 1 : EXTRACTION LABEL:MONTANT ───────────────────────────
            for idx, line in enumerate(lines):
                text = line["text"]
                text_lower = text.lower().strip()

                amount = self._extract_amount(text)
                rate = self._extract_rate(text)

                # Si la ligne n'a pas de montant direct, chercher dans la ligne suivante
                if amount is None and idx + 1 < len(lines):
                    next_line_text = lines[idx + 1]["text"]
                    next_amount = self._extract_amount(next_line_text)
                    if next_amount is not None:
                        matched = self._classify_label(text_lower)
                        if matched and not any(kw in next_line_text.lower() for kw in ALL_SUMMARY_ANCHORS + ALL_SUBTOTAL_KW + ALL_TOTAL_KW):
                            amount = next_amount
                            text = f"{text} {next_line_text}"
                            text_lower = text.lower().strip()

                if amount is not None:
                    matched_type = self._classify_label(text_lower)

                    if matched_type == "subtotal" and subtotal is None:
                        subtotal = amount
                        raw_pairs["subtotal"] = text
                        confidence_hits += 1
                        logger.info(f"[SUMMARY] SUBTOTAL FOUND: {subtotal} (text: '{text}')")
                    elif matched_type in ("vat", "vat_rate") and vat_amount is None:
                        vat_amount = amount
                        raw_pairs["vat_amount"] = text
                        confidence_hits += 1
                        if rate is not None:
                            vat_rate = rate
                        logger.info(f"[SUMMARY] VAT FOUND: {vat_amount} (rate: {vat_rate}%, text: '{text}')")
                    elif matched_type == "total" and total is None:
                        total = amount
                        raw_pairs["total"] = text
                        confidence_hits += 1
                        logger.info(f"[SUMMARY] GROSS TOTAL FOUND: {total} (text: '{text}')")

                if rate is not None and vat_rate is None:
                    if self._classify_label(text_lower) in ("vat", "vat_rate"):
                        vat_rate = rate

        # ── PASSE 2 : RECONSTITUTION MATHÉMATIQUE ────────────────────────────
        if subtotal is not None and total is not None and vat_amount is None:
            vat_amount = round(total - subtotal, 2)
            if vat_amount < 0:
                vat_amount = None
            else:
                logger.info(f"[SUMMARY] VAT CALCULATED (total - subtotal): {vat_amount}")

        if total is not None and vat_amount is not None and subtotal is None:
            subtotal = round(total - vat_amount, 2)
            logger.info(f"[SUMMARY] SUBTOTAL CALCULATED (total - vat): {subtotal}")

        # Calculer la confiance
        max_possible = 3
        confidence = min(1.0, confidence_hits / max_possible) if max_possible > 0 else 0.0

        if subtotal is not None and vat_amount is not None and total is not None:
            expected = round(subtotal + vat_amount, 2)
            if abs(expected - total) < 0.10:
                confidence = min(1.0, confidence + 0.15)

        if confidence_hits == 0 and subtotal is None and vat_amount is None and total is None:
            return None

        logger.info(
            f"[SUMMARY] SUMMARY DETECTED (conf={confidence:.2f}): "
            f"subtotal={subtotal}, vat={vat_amount}, total={total}, rate={vat_rate}"
        )
        logger.info(f"[SUMMARY] SUMMARY STORED for region {source_region}")

        return SummaryData(
            subtotal_ht=subtotal,
            vat_rate=vat_rate,
            vat_amount=vat_amount,
            total_ttc=total,
            currency=currency,
            detection_confidence=round(confidence, 3),
            source_region=source_region,
            raw_pairs=raw_pairs,
        )

    # ───────────────────────────────────────────────────────────────────
    # Classification du label d'une ligne
    # ───────────────────────────────────────────────────────────────────

    def _classify_label(self, text_lower: str) -> Optional[str]:
        """
        Classe le texte d'une ligne comme 'subtotal', 'vat', 'total', 'vat_rate' ou None.
        """
        # Expressions spécifiques de Total TTC d'abord (pour éviter que "Net à payer" soit classé "subtotal" via le mot "net")
        explicit_totals = [
            "net à payer", "net a payer", "gross worth", "grand total",
            "total due", "amount due", "total ttc", "montant ttc", "total général", "total general"
        ]
        for t_kw in explicit_totals:
            if t_kw in text_lower:
                return "total"

        # Subtotal (plus spécifique que total générique)
        for kw in ALL_SUBTOTAL_KW:
            if kw in text_lower:
                return "subtotal"

        # VAT rate
        for kw in ALL_VAT_RATE_KW:
            if kw in text_lower:
                return "vat_rate"

        # VAT amount
        for kw in ALL_VAT_AMOUNT_KW:
            if kw in text_lower:
                return "vat"

        # Total (le plus générique → en dernier)
        for kw in ALL_TOTAL_KW:
            if kw in text_lower:
                return "total"

        return None

    # ───────────────────────────────────────────────────────────────────
    # Extraction montant et taux
    # ───────────────────────────────────────────────────────────────────

    def _extract_amount(self, text: str) -> Optional[float]:
        """Extrait un montant décimal d'un texte (supporte FR et EN)."""
        match = self.AMOUNT_RE.search(text)
        if not match:
            return None
        raw = match.group(1).strip()
        return self._parse_number(raw)

    def _extract_rate(self, text: str) -> Optional[float]:
        """Extrait un taux en pourcentage."""
        match = self.RATE_RE.search(text)
        if not match:
            return None
        raw = match.group(1).replace(",", ".")
        try:
            return float(raw)
        except ValueError:
            return None

    def _parse_number(self, raw: str) -> Optional[float]:
        """Parse un nombre en supportant les formats FR (1 234,56) et EN (1,234.56)."""
        s = raw.strip()
        # Supprimer les espaces internes (séparateurs de milliers)
        s = re.sub(r"[\s\u00a0]", "", s)

        if "." in s and "," in s:
            # Format mixte : déterminer quel est le séparateur décimal
            if s.rfind(".") > s.rfind(","):
                s = s.replace(",", "")        # EN: 1,234.56
            else:
                s = s.replace(".", "").replace(",", ".")  # FR: 1.234,56
        elif "," in s:
            parts = s.split(",")
            if len(parts[-1]) == 2:
                s = s.replace(",", ".")  # FR: 1234,56 → 1234.56
            elif len(parts[-1]) == 3:
                s = s.replace(",", "")   # EN: 1,234 → 1234
            else:
                s = s.replace(",", ".")  # Défaut FR

        try:
            return round(float(s), 2)
        except ValueError:
            return None

    def _detect_currency(self, text: str) -> Optional[str]:
        """Détecte la devise via symboles dans le texte."""
        for symbol, code in CURRENCY_SYMBOLS.items():
            if symbol in text:
                return code
        # Patterns textuels
        currency_text_patterns = [
            (r"\bEUR\b", "EUR"), (r"\bUSD\b", "USD"), (r"\bGBP\b", "GBP"),
            (r"\bCHF\b", "CHF"), (r"\bTND\b", "TND"), (r"\bMAD\b", "MAD"),
        ]
        for pattern, code in currency_text_patterns:
            if re.search(pattern, text, re.IGNORECASE):
                return code
        return None
