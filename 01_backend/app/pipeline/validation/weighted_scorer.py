"""
WeightedScorer — Scoring pondéré par champ pour l'extraction de factures.

Remplace le score `min(field, financial, table)` par un scoring proportionnel
qui reflète l'importance relative de chaque champ dans une facture.

Usage :
    scorer = WeightedScorer()
    result = scorer.compute(extraction_dict)
"""
import logging
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)


# ═══════════════════════════════════════════════════════════════════════
# POIDS PAR CHAMP (total = 100%)
# ═══════════════════════════════════════════════════════════════════════

FIELD_WEIGHTS = {
    "invoice_number":    0.15,
    "invoice_date":      0.10,
    "seller":            0.10,
    "buyer":             0.10,
    "iban":              0.10,
    "items":             0.20,   # Précision × Recall des lignes
    "subtotal":          0.10,
    "vat":               0.05,
    "total":             0.10,
}

# Poids séparé pour la validation financière (bonus)
FINANCIAL_VALIDATION_BONUS = 0.10


@dataclass
class FieldScore:
    """Score d'un champ individuel."""
    field_name: str
    weight: float
    raw_score: float        # 0.0 ou 1.0 (présent/absent)
    weighted_score: float   # raw_score × weight
    status: str             # "✅ FOUND", "❌ MISSING", "⚠️ PARTIAL"
    value: Any = None


@dataclass
class WeightedScoreResult:
    """Résultat du scoring pondéré global."""
    global_score: float              # 0.0 – 1.0
    global_score_pct: float          # 0.0 – 100.0
    field_scores: Dict[str, FieldScore] = field(default_factory=dict)
    reasoning: Dict[str, str] = field(default_factory=dict)
    financial_valid: bool = False
    confidence_boost: float = 0.0
    items_precision: float = 0.0
    items_recall: float = 0.0


class WeightedScorer:
    """
    Calcule un score pondéré reflétant la qualité globale de l'extraction.

    Chaque champ contribue proportionnellement à son poids.
    Un bonus de +10% est accordé si la validation financière passe
    (subtotal + vat ≈ total).
    """

    def __init__(self, tolerance: float = 0.05):
        self.tolerance = tolerance

    def compute(
        self,
        extraction: Dict[str, Any],
        expected_item_count: Optional[int] = None,
    ) -> WeightedScoreResult:
        """
        Calcule le score pondéré d'une extraction.

        Args:
            extraction: Dict contenant les champs extraits
                        (invoice_number, seller, items, subtotal, etc.)
            expected_item_count: Nombre attendu de lignes (si connu) pour calculer le recall

        Returns:
            WeightedScoreResult avec scores détaillés par champ
        """
        field_scores: Dict[str, FieldScore] = {}
        total_weighted = 0.0
        reasoning: Dict[str, str] = {}

        # ─── Scorer chaque champ scalaire ────────────────────────────────
        scalar_fields = {
            "invoice_number": extraction.get("invoice_number"),
            "invoice_date":   extraction.get("invoice_date"),
            "seller":         extraction.get("seller"),
            "buyer":          extraction.get("client") or extraction.get("buyer"),
            "iban":           extraction.get("iban"),
            "subtotal":       extraction.get("subtotal"),
            "vat":            extraction.get("tax") or extraction.get("vat"),
            "total":          extraction.get("total") or extraction.get("grand_total"),
        }

        for field_name, value in scalar_fields.items():
            weight = FIELD_WEIGHTS.get(field_name, 0.0)
            is_present = self._is_present(value)

            raw_score = 1.0 if is_present else 0.0
            weighted = raw_score * weight

            status = "✅ FOUND" if is_present else "❌ MISSING"
            field_scores[field_name] = FieldScore(
                field_name=field_name,
                weight=weight,
                raw_score=raw_score,
                weighted_score=weighted,
                status=status,
                value=value,
            )
            total_weighted += weighted
            reasoning[field_name] = f"{status} ({weight * 100:.0f}%)"

        # ─── Scorer les items (lignes produits) ──────────────────────────
        items = extraction.get("items", [])
        table_data = extraction.get("table", {})
        if not items and isinstance(table_data, dict):
            items = table_data.get("rows", [])

        item_count = len(items) if items else 0
        items_weight = FIELD_WEIGHTS.get("items", 0.20)

        # Calculer la qualité des items
        items_quality = 0.0
        items_precision = 0.0
        items_recall = 0.0

        if item_count > 0:
            # Precision : proportion de lignes complètes (avec qty, price, amount)
            complete_items = 0
            for item in items:
                if isinstance(item, dict):
                    has_desc = self._is_present(self._find_in_item(item, ["description", "designation", "desc"]))
                    has_amount = self._is_present(self._find_in_item(item, ["net_amount", "amount", "net_worth", "montant"]))
                    if has_desc and has_amount:
                        complete_items += 1
            items_precision = complete_items / item_count if item_count > 0 else 0.0

            # Recall : si on connaît le nombre attendu
            if expected_item_count and expected_item_count > 0:
                items_recall = min(1.0, item_count / expected_item_count)
            else:
                # Sans référence, on suppose qu'on a tout (recall = 1.0 si >0 items)
                items_recall = 1.0 if item_count > 0 else 0.0

            # Score items = F1 entre precision et recall
            if items_precision + items_recall > 0:
                items_quality = 2 * (items_precision * items_recall) / (items_precision + items_recall)
            else:
                items_quality = 0.0
        else:
            items_precision = 0.0
            items_recall = 0.0

        items_weighted = items_quality * items_weight
        total_weighted += items_weighted

        status = "✅ FOUND" if item_count > 0 else "❌ MISSING"
        if item_count > 0 and items_precision < 0.5:
            status = "⚠️ PARTIAL"

        field_scores["items"] = FieldScore(
            field_name="items",
            weight=items_weight,
            raw_score=items_quality,
            weighted_score=items_weighted,
            status=f"{status} ({item_count} lignes, precision={items_precision:.0%})",
            value=f"{item_count} items",
        )
        reasoning["items"] = f"{status} | {item_count} lignes, P={items_precision:.0%}, R={items_recall:.0%} ({items_weight * 100:.0f}%)"

        # ─── Bonus validation financière ─────────────────────────────────
        financial_valid = False
        confidence_boost = 0.0

        subtotal_num = self._to_float(scalar_fields.get("subtotal"))
        vat_num = self._to_float(scalar_fields.get("vat"))
        total_num = self._to_float(scalar_fields.get("total"))

        if subtotal_num is not None and vat_num is not None and total_num is not None:
            expected_total = subtotal_num + vat_num
            if abs(expected_total - total_num) <= self.tolerance:
                financial_valid = True
                confidence_boost = FINANCIAL_VALIDATION_BONUS
                total_weighted += confidence_boost
                reasoning["financial_validation"] = f"✅ PASSED: {subtotal_num} + {vat_num} ≈ {total_num} (+{FINANCIAL_VALIDATION_BONUS * 100:.0f}%)"
            else:
                reasoning["financial_validation"] = f"❌ FAILED: {subtotal_num} + {vat_num} = {round(expected_total, 2)} ≠ {total_num}"
        else:
            reasoning["financial_validation"] = "⚠️ SKIPPED: données insuffisantes"

        # ─── Score final ─────────────────────────────────────────────────
        global_score = min(1.0, total_weighted)

        logger.info(
            f"[WEIGHTED-SCORER] Global={global_score:.2%} | "
            f"Items={items_quality:.2%} (P={items_precision:.2%} R={items_recall:.2%}) | "
            f"Financial={'✅' if financial_valid else '❌'} | "
            f"Boost={confidence_boost:.2%}"
        )

        return WeightedScoreResult(
            global_score=round(global_score, 4),
            global_score_pct=round(global_score * 100, 2),
            field_scores=field_scores,
            reasoning=reasoning,
            financial_valid=financial_valid,
            confidence_boost=confidence_boost,
            items_precision=round(items_precision, 4),
            items_recall=round(items_recall, 4),
        )

    # ─── Helpers ─────────────────────────────────────────────────────────

    def _is_present(self, value) -> bool:
        """Vérifie qu'une valeur est non-nulle et non-vide."""
        if value is None:
            return False
        s = str(value).strip()
        return s not in ("", "None", "null", "N/A", "n/a", "0", "0.0", "0.00")

    def _to_float(self, value) -> Optional[float]:
        """Convertit une valeur en float si possible."""
        if value is None:
            return None
        try:
            s = str(value).strip().replace(" ", "").replace("\u00a0", "")
            if "," in s and "." in s:
                if s.rfind(".") > s.rfind(","):
                    s = s.replace(",", "")
                else:
                    s = s.replace(".", "").replace(",", ".")
            elif "," in s:
                s = s.replace(",", ".")
            return float(s)
        except (ValueError, TypeError):
            return None

    def _find_in_item(self, item: dict, keys: List[str]) -> Any:
        """Cherche la première clé existante dans un item."""
        for k in keys:
            if k in item:
                val = item[k]
                # Si c'est un FieldExtractionResult, prendre la valeur
                if hasattr(val, "value"):
                    return val.value
                return val
            # Case-insensitive
            for actual_key, v in item.items():
                if actual_key.lower() == k.lower():
                    if hasattr(v, "value"):
                        return v.value
                    return v
        return None
