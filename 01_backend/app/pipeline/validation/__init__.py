import re
import math
from typing import Any, Dict, List, Tuple, Optional
from dataclasses import dataclass, asdict

# =================================================================
# CORRESPONDANCE EN-TÊTE DE COLONNE / MOT-CLÉ
# =================================================================

def header_matches(header: str, keyword: str) -> bool:
    """Vrai si l'en-tête de colonne contient le mot-clé.

    Un mot-clé court (≤ 3 lettres : « pu », « qte », « tva »…) doit être un mot entier :
    « pu » reconnaît « P.U.(3) » ou « PU HT » mais pas « Puissance / Débit »,
    qui est une colonne différente sur les factures STEG.
    """
    h = str(header).lower()
    kw = keyword.lower()
    if len(re.sub(r"[^\w]", "", kw)) > 3:
        return kw in h
    return re.search(rf"(?<![a-zà-ÿ]){re.escape(kw)}(?![a-zà-ÿ])", h) is not None


# =================================================================
# STRUCTURES DE DONNEES
# =================================================================

@dataclass
class ValidationMetrics:
    completeness_score: float
    financial_score: float
    trust_score: float
    final_score: float

@dataclass
class ValidationIssue:
    severity: str
    code: str
    field: str
    row_index: Optional[int]
    message: str

@dataclass
class ValidationReport:
    completeness_score: float
    financial_score: float
    trust_score: float
    final_score: float
    issues: List[ValidationIssue]


class FinancialReconciliator:
    # =========================================================================
    # MOTS-CLES MULTILINGUES pour la recherche dynamique de colonnes
    # Français, Anglais et Arabe
    # =========================================================================
    QTY_KEYWORDS = ["qty", "quant", "qte", "الكمية", "عدد"]
    PRICE_KEYWORDS = [
        "unit price", "prix unitaire", "u. price", "pu", "p.u",
        "net price", "prix net", "price", "prix", "unit", "سعر", "ثمن", "السعر"
    ]
    AMOUNT_KEYWORDS = [
        "net worth", "gross worth", "net amount", "montant ht", "total ht",
        "amount", "total", "montant", "worth", "المبلغ", "المجموع", "الاجمالي"
    ]
    VAT_RATE_KEYWORDS = ["vat", "tva", "tax", "taxe"]
    TAX_AMOUNT_KEYWORDS = ["tax amount", "montant tva", "montant taxe", "taxe", "الضريبة"]
    DESC_KEYWORDS = ["desc", "design", "article", "produit", "الوصف", "البيان", "التعيين"]
    DISCOUNT_KEYWORDS = ["discount", "remise", "rebate", "sls", "خصم", "تخفيض"]

    CRITICAL_FIELDS = [
        "invoice_number",
        "invoice_date",
        "seller",
        "total"
    ]

    def __init__(self, tolerance: float = 0.05):
        self.tolerance = tolerance

    def _find_key(self, row: Dict[str, Any], keywords: List[str]) -> str | None:
        for kw in keywords:
            for k in row:
                if header_matches(k, kw):
                    return k
        return None

    def clean_number(self, value: Any) -> float | None:
        if value is None or str(value).strip() in ["", "None", "null"]:
            return None
        s = str(value).strip()
        s = re.sub(r'(\d)[\s\u00a0]+(\d{3}(?:[,.]|$))', r'\1,\2', s)
        s = re.sub(r"[^\d.,\-]", "", s)
        if not s:
            return None
        if "." in s and "," in s:
            if s.rfind(".") > s.rfind(","):
                s = s.replace(",", "")
            else:
                s = s.replace(".", "").replace(",", ".")
        elif "," in s:
            parts = s.split(",")
            if len(parts[-1]) == 3:
                s = s.replace(",", "")
            else:
                s = s.replace(",", ".")
        try:
            return float(s)
        except ValueError:
            return None

    def reconcile_invoice(self, invoice_data: Dict[str, Any]) -> Dict[str, Any]:
        """
        Reconcilie la facture, calcule les scores (Completeness, Financial, Trust),
        et liste les anomalies structurees.
        """
        reconciled_data = invoice_data.copy()
        issues: List[ValidationIssue] = []

        # =====================================================
        # 1. EVALUATION COMPLETENESS (Champs d'en-tete)
        # =====================================================
        completeness_penalties = 0.0

        for field in self.CRITICAL_FIELDS:
            # Pour total, on verifie total ou grand_total
            if field == "total" and (invoice_data.get("total") or invoice_data.get("grand_total")):
                continue
            val = invoice_data.get(field)
            if not val or str(val).strip() in ["", "None", "null"]:
                completeness_penalties += 10.0
                issues.append(ValidationIssue(
                    severity="CRITICAL",
                    code=f"MISSING_{field.upper()}",
                    field=field,
                    row_index=None,
                    message=f"Champ critique manquant: {field}"
                ))

        # Nettoyage des metadonnees
        subtotal = self.clean_number(invoice_data.get("subtotal"))
        tax = self.clean_number(invoice_data.get("tax"))
        discount = self.clean_number(invoice_data.get("discount"))
        total = self.clean_number(invoice_data.get("total"))
        grand_total = self.clean_number(invoice_data.get("grand_total"))

        if grand_total is None and total is not None:
            grand_total = total
        elif total is None and grand_total is not None:
            total = grand_total

        reconciled_data["subtotal"] = subtotal
        reconciled_data["tax"] = tax
        reconciled_data["discount"] = discount
        reconciled_data["total"] = total
        reconciled_data["grand_total"] = grand_total

        # =====================================================
        # 2. EVALUATION DES LIGNES (Completeness + Financial)
        # =====================================================
        table = invoice_data.get("table", {})
        rows = table.get("rows", []) if isinstance(table, dict) else []

        if not rows:
            completeness_penalties += 20.0
            issues.append(ValidationIssue(
                severity="MAJOR",
                code="MISSING_ROWS",
                field="table.rows",
                row_index=None,
                message="Aucune ligne de tableau detectee"
            ))

        calculated_subtotal = 0.0
        
        financial_penalties = 0.0
        reconciled_rows = []

        for idx, row in enumerate(rows):
            corrected_row = row.copy()
            qty_key = self._find_key(row, self.QTY_KEYWORDS)
            price_key = self._find_key(row, self.PRICE_KEYWORDS)
            amount_key = self._find_key(row, self.AMOUNT_KEYWORDS)
            
            qty = self.clean_number(row.get(qty_key)) if qty_key else None
            price = self.clean_number(row.get(price_key)) if price_key else None
            amount = self.clean_number(row.get(amount_key)) if amount_key else None
            
            # Penalites Completeness par ligne (max 20 points au total)
            row_penalty = 20.0 / len(rows) if rows else 0.0
            is_row_incomplete = False
            
            if qty is None:
                is_row_incomplete = True
                issues.append(ValidationIssue("MAJOR", "MISSING_QUANTITY", qty_key or "qty", idx, "Quantite manquante ou invalide"))
            if price is None:
                is_row_incomplete = True
                issues.append(ValidationIssue("CRITICAL", "MISSING_UNIT_PRICE", price_key or "price", idx, "Prix unitaire manquant ou invalide"))
            if amount is None:
                is_row_incomplete = True
                issues.append(ValidationIssue("MAJOR", "MISSING_LINE_AMOUNT", amount_key or "amount", idx, "Montant de ligne manquant"))

            if is_row_incomplete:
                completeness_penalties += row_penalty
            
            # Validation Financial par ligne (max 40 points au total)
            fin_row_penalty = 40.0 / len(rows) if rows else 0.0
            
            if qty is not None and price is not None:
                expected_amount = round(qty * price, 2)
                if amount is not None:
                    if abs(amount - expected_amount) > self.tolerance:
                        financial_penalties += fin_row_penalty
                        issues.append(ValidationIssue("CRITICAL", "INVALID_LINE_TOTAL", amount_key or "amount", idx, f"Erreur calcul ligne: {qty} * {price} != {amount}"))
                calculated_subtotal += (amount if amount is not None else expected_amount)
            elif amount is not None:
                calculated_subtotal += amount

            reconciled_rows.append(corrected_row)
        
        if isinstance(table, dict):
            reconciled_data["table"]["rows"] = reconciled_rows

        # =====================================================
        # 3. EVALUATION FINANCIAL GLOBALE (Sous-total & Total)
        # =====================================================
        # Max 60 points pour l'evaluation globale (30 subtotal, 30 total)
        
        # Validation Subtotal
        if subtotal is not None:
            if abs(subtotal - calculated_subtotal) > self.tolerance:
                financial_penalties += 30.0
                issues.append(ValidationIssue("CRITICAL", "INVALID_SUBTOTAL", "subtotal", None, f"Sous-total declare ({subtotal}) != Somme lignes ({round(calculated_subtotal,2)})"))
        
        # Validation Total
        final_target = total if total is not None else grand_total
        expected_total = subtotal if (subtotal is not None and (not rows or calculated_subtotal == 0.0)) else calculated_subtotal
        if discount is not None:
            expected_total -= discount
        if tax is not None:
            expected_total += tax
            
        if final_target is not None:
            if abs(final_target - expected_total) > self.tolerance:
                financial_penalties += 30.0
                issues.append(ValidationIssue("CRITICAL", "INVALID_TOTAL", "total", None, f"Total declare ({final_target}) != Sous-total + Taxes - Remises ({round(expected_total,2)})"))

        # =====================================================
        # 4. CALCUL DES SCORES FINAUX (WEIGHTED SCORER V2)
        # =====================================================
        from app.pipeline.validation.weighted_scorer import WeightedScorer
        weighted_scorer = WeightedScorer(tolerance=self.tolerance)
        weighted_res = weighted_scorer.compute(invoice_data)

        field_accuracy = max(0.0, min(100.0, 100.0 - completeness_penalties))
        financial_accuracy = max(0.0, min(100.0, 100.0 - financial_penalties))
        
        # Table accuracy : calculee sur la validite des lignes
        if not rows:
            table_accuracy = 0.0
        else:
            table_errors = sum(1 for issue in issues if issue.row_index is not None)
            table_accuracy = max(0.0, min(100.0, 100.0 - (table_errors / len(rows) * 100.0)))

        # Score global pondéré v2
        global_score = weighted_res.global_score_pct
        
        # Validation financiere globale (Tolerance 0.01)
        has_critical_fin_error = any(
            issue.severity == "CRITICAL" and issue.code in ["INVALID_TOTAL", "INVALID_SUBTOTAL", "INVALID_LINE_TOTAL"]
            for issue in issues
        )
        financial_validation_status = "FAILED" if has_critical_fin_error else "PASSED"

        report = ValidationReport(
            completeness_score=round(field_accuracy, 2),
            financial_score=round(financial_accuracy, 2),
            trust_score=round(table_accuracy, 2),
            final_score=round(global_score, 2),
            issues=issues
        )

        # =====================================================
        # 5. INTEGRATION ET CONFORMITE JSON STRICTE
        # =====================================================
        reconciled_data["confidence_score"] = round(weighted_res.global_score, 4)
        reconciled_data["weighted_score_details"] = {
            "global_score": weighted_res.global_score,
            "financial_valid": weighted_res.financial_valid,
            "reasoning": weighted_res.reasoning,
        }
        reconciled_data["financial_validation"] = financial_validation_status
        reconciled_data["validation_warnings"] = [asdict(issue) for issue in issues]
        
        summary = (
            f"Validation comptable: {financial_validation_status}. "
            f"Score Global Pondéré: {round(global_score, 1)}% "
            f"(Champs: {round(field_accuracy)}%, Finance: {round(financial_accuracy)}%, Tableau: {round(table_accuracy)}%). "
            f"Anomalies: {len(issues)}."
        )
        reconciled_data["validation_summary"] = summary
        
        # Formater la sortie sous le schema JSON strict demande
        reconciled_data["strict_export"] = self.build_strict_json(reconciled_data, report, financial_validation_status)
        
        return reconciled_data

    def build_strict_json(self, data: Dict[str, Any], report: ValidationReport, financial_validation_status: str) -> Dict[str, Any]:
        """
        Génère la structure JSON comptable exacte selon les règles strictes.
        """
        table = data.get("table", {})
        rows = table.get("rows", []) if isinstance(table, dict) else []

        items = []
        computed_subtotal = 0.0
        computed_vat = 0.0

        for idx, row in enumerate(rows):
            qty = self.clean_number(row.get(self._find_key(row, self.QTY_KEYWORDS))) or 1.0
            price = self.clean_number(row.get(self._find_key(row, self.PRICE_KEYWORDS))) or 0.0
            net = self.clean_number(row.get(self._find_key(row, self.AMOUNT_KEYWORDS)))

            if qty > 1 and price > 0:
                expected_net = round(qty * price, 2)
                if net is None or abs(net - price) < 0.01:
                    net = expected_net
            elif net is None:
                net = round(qty * price, 2)

            vat_r = self.clean_number(row.get(self._find_key(row, self.VAT_RATE_KEYWORDS))) or 0.0
            vat_a = self.clean_number(row.get(self._find_key(row, self.TAX_AMOUNT_KEYWORDS))) or round(net * (vat_r / 100.0 if vat_r > 1 else vat_r), 2)
            gross = round(net + vat_a, 2)

            computed_subtotal += net
            computed_vat += vat_a

            desc = row.get(self._find_key(row, self.DESC_KEYWORDS)) or row.get("description") or f"Article {idx+1}"

            items.append({
                "description": desc,
                "quantity": qty,
                "unit_price": price,
                "net_amount": net,
                "vat_rate": vat_r,
                "vat_amount": vat_a,
                "gross_amount": gross
            })

        subtotal = data.get("subtotal") or round(computed_subtotal, 2)
        vat_total = data.get("tax") or round(computed_vat, 2)
        grand_total = data.get("total") or round(subtotal + vat_total, 2)

        return {
            "invoice_number": data.get("invoice_number") or "",
            "invoice_date": data.get("invoice_date") or "",
            "seller": {
                "name": data.get("seller") or "",
                "address": data.get("seller_address") or "",
                "tax_id": data.get("seller_tax_id") or "",
                "vat_id": data.get("seller_vat_id") or "",
                "iban": data.get("seller_iban") or ""
            },
            "client": {
                "name": data.get("client_name") or "",
                "address": data.get("client_address") or "",
                "tax_id": data.get("client_tax_id") or "",
                "vat_id": data.get("client_vat_id") or ""
            },
            "currency": data.get("currency") or "EUR",
            "items": items,
            "totals": {
                "subtotal": subtotal,
                "vat_total": vat_total,
                "grand_total": grand_total,
                "computed_subtotal": round(computed_subtotal, 2),
                "computed_vat": round(computed_vat, 2),
                "computed_total": round(computed_subtotal + computed_vat, 2)
            },
            "validation": {
                "financial_validation": financial_validation_status,
                "tolerance": self.tolerance,
                "issues": [asdict(iss) for iss in report.issues]
            },
            "score": {
                "field_accuracy": report.completeness_score,
                "financial_accuracy": report.financial_score,
                "table_accuracy": report.trust_score,
                "global_score": report.final_score
            }
        }
