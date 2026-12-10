"""
TableClassifier — Classe les groupes de lignes OCR en types de tableaux :
PRODUCTS_TABLE, VAT_TABLE, BANK_TABLE, PAYMENT_TABLE, UNKNOWN.

Permet au moteur PP-OCR de ne parser que le tableau produits
et de router le tableau TVA vers le SummaryExtractor.

Usage :
    classifier = TableClassifier()
    table_type = classifier.classify(header_texts, data_rows)
"""
import re
import logging
from enum import Enum
from typing import Any, Dict, List, Optional, Tuple
from dataclasses import dataclass

logger = logging.getLogger(__name__)


class TableType(str, Enum):
    PRODUCTS_TABLE = "PRODUCTS_TABLE"
    VAT_TABLE = "VAT_TABLE"
    BANK_TABLE = "BANK_TABLE"
    PAYMENT_TABLE = "PAYMENT_TABLE"
    UNKNOWN = "UNKNOWN"


@dataclass
class ClassifiedTable:
    """Résultat de classification d'un tableau."""
    table_type: TableType
    confidence: float               # 0.0 – 1.0
    matching_keywords: List[str]    # mots-clés qui ont déclenché la classification
    row_count: int


# ═══════════════════════════════════════════════════════════════════════
# DICTIONNAIRES DE DÉTECTION (multilingues)
# ═══════════════════════════════════════════════════════════════════════

# Colonnes typiques d'un tableau PRODUITS
PRODUCT_COLUMN_KW = [
    # EN
    "description", "designation", "item", "product", "service",
    "qty", "quantity", "unit price", "u. price", "u.price",
    "net worth", "net amount", "amount", "gross worth", "gross amount",
    # FR
    "désignation", "article", "produit", "quantité", "qte",
    "prix unitaire", "p.u", "montant ht", "montant ttc",
    # AR
    "الوصف", "البيان", "التعيين", "الكمية", "السعر", "المبلغ",
    # DE
    "bezeichnung", "menge", "einzelpreis", "gesamtpreis",
    # ES
    "descripción", "cantidad", "precio unitario", "importe",
    # IT
    "descrizione", "quantità", "prezzo unitario", "importo",
]

# Colonnes typiques d'un tableau TVA / SUMMARY
VAT_TABLE_KW = [
    # EN
    "vat rate", "vat %", "vat", "tax rate", "tax",
    "net worth", "gross worth", "taxable", "tax amount",
    # FR
    "taux tva", "tva", "base ht", "montant tva",
    # AR
    "نسبة الضريبة", "الضريبة", "معدل",
    # DE
    "mwst", "steuersatz", "netto", "brutto",
    # ES
    "tipo iva", "iva", "base", "cuota",
    # IT
    "aliquota", "iva", "imponibile",
]

# Mots-clés d'un tableau BANCAIRE
BANK_TABLE_KW = [
    "iban", "bic", "swift", "rib", "bank", "banque",
    "account", "compte", "sort code", "routing",
    "البنك", "الحساب", "رقم الحساب",
    "bankverbindung", "kontonummer",
    "cuenta bancaria", "conto bancario",
]

# Mots-clés d'un tableau de PAIEMENT
PAYMENT_TABLE_KW = [
    "payment", "mode", "deadline", "due date", "terms",
    "paiement", "échéance", "mode de paiement", "date limite",
    "conditions", "delay", "délai",
    "الدفع", "طريقة الدفع", "تاريخ الاستحقاق",
    "zahlungsbedingungen", "fälligkeitsdatum",
    "forma de pago", "vencimiento",
    "modalità di pagamento", "scadenza",
]


class TableClassifier:
    """
    Classe un tableau OCR détecté en l'un des types suivants :
    PRODUCTS_TABLE, VAT_TABLE, BANK_TABLE, PAYMENT_TABLE, UNKNOWN.

    La classification se fait par scoring pondéré des mots-clés
    trouvés dans les en-têtes et données du tableau.
    """

    def __init__(self):
        self.keyword_map = {
            TableType.PRODUCTS_TABLE: PRODUCT_COLUMN_KW,
            TableType.VAT_TABLE: VAT_TABLE_KW,
            TableType.BANK_TABLE: BANK_TABLE_KW,
            TableType.PAYMENT_TABLE: PAYMENT_TABLE_KW,
        }

    def classify(
        self,
        header_texts: List[str],
        data_rows: List[Dict[str, Any]],
    ) -> ClassifiedTable:
        """
        Classifie un tableau à partir de ses en-têtes et données.

        Args:
            header_texts: Liste des textes d'en-tête du tableau (noms de colonnes)
            data_rows: Liste de dicts représentant les lignes de données

        Returns:
            ClassifiedTable avec type, confiance et mots-clés matchés
        """
        row_count = len(data_rows)

        # Construire le texte combiné (en-têtes + premières lignes de données)
        combined_text = " ".join(header_texts).lower()
        # Ajouter les clés des premières lignes de données
        for row in data_rows[:3]:
            if isinstance(row, dict):
                combined_text += " " + " ".join(str(k).lower() for k in row.keys())
                combined_text += " " + " ".join(str(v).lower() for v in row.values() if v)

        # Scorer chaque type
        scores: Dict[TableType, Tuple[float, List[str]]] = {}
        for table_type, keywords in self.keyword_map.items():
            score, matched = self._score_keywords(combined_text, keywords)
            scores[table_type] = (score, matched)

        # Heuristiques supplémentaires
        # PRODUCTS_TABLE : bonus si >2 lignes de données
        prod_score, prod_matched = scores[TableType.PRODUCTS_TABLE]
        if row_count > 2:
            prod_score += 0.15
        if row_count > 5:
            prod_score += 0.10
        # Présence de colonnes numériques (qty, price, amount)
        has_numeric_cols = any(
            kw in combined_text for kw in ["qty", "quantity", "prix", "price", "amount", "montant", "الكمية"]
        )
        if has_numeric_cols:
            prod_score += 0.20
        scores[TableType.PRODUCTS_TABLE] = (prod_score, prod_matched)

        # VAT_TABLE : bonus si <5 lignes, malus si >7 lignes
        vat_score, vat_matched = scores[TableType.VAT_TABLE]
        if row_count <= 4:
            vat_score += 0.10
        elif row_count > 7:
            vat_score -= 0.20
        scores[TableType.VAT_TABLE] = (vat_score, vat_matched)

        # BANK_TABLE : très peu de lignes (1-3)
        bank_score, bank_matched = scores[TableType.BANK_TABLE]
        if row_count <= 3:
            bank_score += 0.10
        scores[TableType.BANK_TABLE] = (bank_score, bank_matched)

        # Trouver le meilleur score
        best_type = TableType.UNKNOWN
        best_score = 0.0
        best_matched: List[str] = []

        for table_type, (score, matched) in scores.items():
            if score > best_score:
                best_score = score
                best_type = table_type
                best_matched = matched

        # Seuil minimum de confiance
        if best_score < 0.15:
            best_type = TableType.UNKNOWN
            best_matched = []

        confidence = min(1.0, best_score)

        logger.info(
            f"[TABLE-CLASSIFIER] Type={best_type.value} | "
            f"Confidence={confidence:.2f} | "
            f"Rows={row_count} | "
            f"Keywords={best_matched[:5]}"
        )

        return ClassifiedTable(
            table_type=best_type,
            confidence=round(confidence, 3),
            matching_keywords=best_matched,
            row_count=row_count,
        )

    def classify_all(
        self,
        tables: List[Dict[str, Any]],
    ) -> Dict[TableType, List[Dict[str, Any]]]:
        """
        Classifie une liste de tableaux détectés et les regroupe par type.

        Args:
            tables: Liste de dicts avec 'headers' (List[str]) et 'rows' (List[Dict])

        Returns:
            Dict[TableType, List[table_data]]
        """
        result: Dict[TableType, List] = {t: [] for t in TableType}

        for table in tables:
            headers = table.get("headers", table.get("columns", []))
            rows = table.get("rows", [])
            classification = self.classify(headers, rows)
            table["classification"] = classification
            result[classification.table_type].append(table)

        return result

    def _score_keywords(self, text: str, keywords: List[str]) -> Tuple[float, List[str]]:
        """
        Calcule un score normalisé de matching des mots-clés.

        Returns:
            (score: float, matched_keywords: List[str])
        """
        matched = []
        for kw in keywords:
            if kw.lower() in text:
                matched.append(kw)

        if not matched:
            return 0.0, []

        # Score = proportion de mots-clés matchés, pondérée par diversité
        # Un match de 3 mots-clés différents est plus fiable qu'un seul
        base_score = len(matched) / max(len(keywords), 1)
        diversity_bonus = min(0.3, len(matched) * 0.08)

        return round(base_score + diversity_bonus, 4), matched
