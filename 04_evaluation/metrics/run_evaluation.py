#!/usr/bin/env python3
"""
run_evaluation.py - Script d'evaluation P33 EnergyInvoice Checker
==================================================================
Calcule automatiquement les metriques exigees par le prof :
  1. F1-Score d'extraction (Precision + Rappel sur montants HT, TVA, TTC)
  2. Precision des alertes financieres (detection d'incoherences)
  3. Comparatif vs Baseline (simple regex naif sans OCR guide)

Usage :
    python run_evaluation.py

Prerequis :
    - Le serveur FastAPI doit tourner sur http://127.0.0.1:8000
    - Les factures PDF doivent etre dans 03_data/energy_invoices/
    - La verite terrain doit etre dans 03_data/ground_truth/ground_truth.json

Auteur : Haitham Chtourou
Projet : P33 EnergyInvoice Checker - Mini-Projet Web & IA 2026
"""

import json
import os
import sys
import requests
from pathlib import Path
from typing import Optional

# =============================================================================
#  CONFIGURATION
# =============================================================================
API_BASE_URL  = os.getenv("EVAL_API_URL", "http://127.0.0.1:8000")
DATA_DIR      = Path(__file__).parent.parent.parent / "03_data"
INVOICES_DIR  = DATA_DIR / "energy_invoices"
GROUND_TRUTH  = DATA_DIR / "ground_truth" / "ground_truth.json"
RESULTS_DIR   = DATA_DIR / "sample_results"
TOLERANCE_EUR = 0.05   # Tolerance d'erreur sur les montants (+-0.05 euros)


# =============================================================================
#  HELPERS
# =============================================================================

def load_ground_truth() -> list:
    """Charge la verite terrain depuis ground_truth.json."""
    if not GROUND_TRUTH.exists():
        print(f"[ERREUR] Fichier introuvable : {GROUND_TRUTH}")
        print("  -> Remplir 03_data/ground_truth/ground_truth.json d'abord !")
        sys.exit(1)
    with open(GROUND_TRUTH, encoding="utf-8") as f:
        data = json.load(f)
    entries = [e for e in data.get("factures", []) if not e.get("file", "").startswith("REMPLACER")]
    if not entries:
        print("[ERREUR] Aucune vraie facture dans ground_truth.json.")
        print("  -> Remplacer les entrees template par vos vraies factures d'energie.")
        sys.exit(1)
    return entries


def upload_and_extract(pdf_path: Path) -> Optional[dict]:
    """Envoie une facture (PDF ou image) a l'API FastAPI et recupere les resultats."""
    ext = pdf_path.suffix.lower()
    mime_map = {
        ".pdf": "application/pdf",
        ".png": "image/png",
        ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg",
        ".webp": "image/webp",
    }
    mime = mime_map.get(ext, "application/pdf")
    for attempt in range(2):
        try:
            with open(pdf_path, "rb") as f:
                resp = requests.post(
                    f"{API_BASE_URL}/documents/upload",
                    files={"file": (pdf_path.name, f, mime)},
                    data={"extractor_type": "ppocr"},
                    timeout=240,
                )
            if resp.status_code in (200, 201):
                return resp.json()
            print(f"  [WARN] API a retourne {resp.status_code} pour {pdf_path.name}: {resp.text[:200]}")
            return None
        except requests.exceptions.ReadTimeout:
            if attempt == 0:
                print(f"  [RETRY] Timeout sur {pdf_path.name}, nouvelle tentative...")
                continue
            print(f"  [WARN] Timeout sur {pdf_path.name} apres 2 tentatives")
            return None
        except requests.exceptions.ConnectionError:
            print("[ERREUR] Impossible de contacter l'API.")
            print("  -> Lancer : python -m uvicorn app.main:app --reload (depuis 01_backend/)")
            return None
        except Exception as e:
            print(f"  [WARN] Erreur sur {pdf_path.name} : {e}")
            return None


def run_baseline_regex(pdf_path: Path) -> dict:
    """
    Baseline naive : extraction par regex simple sur texte PDF brut.
    Demontre la superiorite de notre pipeline OCR+IA.
    """
    import re
    text = ""
    doc = None
    try:
        import pypdfium2 as pdfium
        doc = pdfium.PdfDocument(str(pdf_path))
        text = doc[0].get_textpage().get_text_range()
    except Exception:
        pass
    finally:
        if doc is not None:
            try:
                doc.close()
            except Exception:
                pass

    patterns = {
        "montant_ht":  r"(?:HT|hors.tax[e]?s?)\s*:?\s*([0-9]+[.,][0-9]{1,2})",
        "montant_tva": r"(?:TVA|tva|taxe)\s*:?\s*([0-9]+[.,][0-9]{1,2})",
        "montant_ttc": r"(?:TTC|ttc|total)\s*:?\s*([0-9]+[.,][0-9]{1,2})",
    }
    result = {}
    for field, pat in patterns.items():
        m = re.search(pat, text, re.IGNORECASE)
        if m:
            try:
                result[field] = float(m.group(1).replace(",", "."))
            except ValueError:
                pass
    return result


def _first_not_none(*vals):
    for v in vals:
        if v is not None:
            return v
    return None


def is_match(extracted_val, true_val, tolerance=TOLERANCE_EUR) -> bool:
    """Verifie si une valeur extraite correspond a la verite terrain."""
    if extracted_val is None or true_val is None:
        return False
    try:
        return abs(float(extracted_val) - float(true_val)) <= tolerance
    except (TypeError, ValueError):
        return str(extracted_val).strip().lower() == str(true_val).strip().lower()


def compute_f1(tp: int, fp: int, fn: int) -> tuple:
    """Calcule Precision, Rappel et F1-score."""
    precision = tp / (tp + fp) if (tp + fp) > 0 else 0.0
    recall    = tp / (tp + fn) if (tp + fn) > 0 else 0.0
    f1 = 2 * precision * recall / (precision + recall) if (precision + recall) > 0 else 0.0
    return round(precision, 4), round(recall, 4), round(f1, 4)


# =============================================================================
#  EVALUATION PRINCIPALE
# =============================================================================

def run_evaluation():
    print("\n" + "="*65)
    print("  P33 EnergyInvoice Checker -- Rapport d'Evaluation")
    print("="*65)

    gt_entries = load_ground_truth()
    print(f"\n[INFO] {len(gt_entries)} factures dans la verite terrain.\n")

    FIELDS = ["montant_ht", "montant_tva", "montant_ttc"]
    # Compteurs par champ : modele vs baseline
    cnt = {f: {"tp": 0, "fp": 0, "fn": 0} for f in FIELDS}
    cnt_b = {f: {"tp": 0, "fp": 0, "fn": 0} for f in FIELDS}
    # Compteurs alertes
    a_tp = a_fp = a_fn = a_tn = 0

    details = []
    failed = []  # factures non evaluees (introuvables, erreur API, timeout)

    for entry in gt_entries:
        pdf_name = entry.get("file", "")
        pdf_path = INVOICES_DIR / pdf_name

        print(f"  Traitement : {pdf_name}")

        if not pdf_path.exists():
            print(f"    [SKIP] Introuvable dans 03_data/energy_invoices/")
            failed.append({"file": pdf_name, "reason": "introuvable"})
            continue

        # --- Notre modele via API ---
        api_result = upload_and_extract(pdf_path)
        if not api_result:
            failed.append({"file": pdf_name, "reason": "echec API / timeout"})
            continue

        extraction = api_result.get("extraction", api_result)
        extracted = {
            "montant_ht":  _first_not_none(extraction.get("sous_total"), extraction.get("subtotal"), extraction.get("montant_ht")),
            "montant_tva": _first_not_none(extraction.get("taxe"), extraction.get("tax"), extraction.get("tva"), extraction.get("montant_tva")),
            "montant_ttc": _first_not_none(extraction.get("total"), extraction.get("montant_ttc")),
        }
        # Detection d'alerte financiere depuis les avertissements/rapport + verification directe HT+TVA vs TTC
        warnings_list = extraction.get("avertissements") or []
        fin_codes = {"INVALID_TOTAL", "INVALID_SUBTOTAL", "INVALID_LINE_TOTAL"}
        has_fin_warning = any(
            isinstance(w, dict) and w.get("code") in fin_codes
            for w in warnings_list
        )
        fin_report = extraction.get("financial_report") or {}
        fin_report_invalid = fin_report.get("valid") is False
        ht_val, tva_val, ttc_val = extracted["montant_ht"], extracted["montant_tva"], extracted["montant_ttc"]
        direct_mismatch = (
            ht_val is not None and tva_val is not None and ttc_val is not None
            and abs((float(ht_val) + float(tva_val)) - float(ttc_val)) > TOLERANCE_EUR
        )
        alert_raised  = has_fin_warning or fin_report_invalid or direct_mismatch
        true_coherent = entry.get("is_coherent", True)

        # --- Baseline regex ---
        baseline = run_baseline_regex(pdf_path)

        row = {"file": pdf_name, "fields": {}, "alert_status": ""}

        for f in FIELDS:
            gt_val   = entry.get(f)
            ext_val  = extracted.get(f)
            base_val = baseline.get(f)

            # Modele
            if gt_val is not None:
                if is_match(ext_val, gt_val):  cnt[f]["tp"] += 1
                else:
                    cnt[f]["fn"] += 1
                    if ext_val is not None: cnt[f]["fp"] += 1
            elif ext_val is not None:
                cnt[f]["fp"] += 1

            # Baseline
            if gt_val is not None:
                if is_match(base_val, gt_val): cnt_b[f]["tp"] += 1
                else:
                    cnt_b[f]["fn"] += 1
                    if base_val is not None: cnt_b[f]["fp"] += 1
            elif base_val is not None:
                cnt_b[f]["fp"] += 1

            match_symbol = "OK" if is_match(ext_val, gt_val) else "ERREUR"
            print(f"    {f:20s}: verite={gt_val:<10} notre={str(ext_val):<10} baseline={str(base_val):<10} [{match_symbol}]")
            row["fields"][f] = {"gt": gt_val, "extracted": ext_val, "baseline": base_val, "match": is_match(ext_val, gt_val)}

        # --- Alertes financieres ---
        if   not true_coherent and alert_raised:     a_tp += 1; a_status = "Alerte correcte (TP)"
        elif not true_coherent and not alert_raised: a_fn += 1; a_status = "Alerte manquee (FN)"
        elif true_coherent and alert_raised:         a_fp += 1; a_status = "Fausse alerte (FP)"
        else:                                        a_tn += 1; a_status = "Pas d'alerte (TN)"
        print(f"    {'alerte_financiere':20s}: {a_status}\n")
        row["alert_status"] = a_status
        details.append(row)

    # =========================================================================
    #  RAPPORT FINAL
    # =========================================================================
    print("="*65)
    print("  RESULTATS FINAUX")
    print("="*65)

    print("\nF1-Score d'extraction -- Notre Modele vs Baseline Naive :")
    print(f"  {'Champ':<22} {'Notre F1':>12} {'Baseline F1':>13} {'Gain':>8}")
    print(f"  {'-'*58}")
    f1_list = []
    for f in FIELDS:
        p, r, f1    = compute_f1(cnt[f]["tp"], cnt[f]["fp"], cnt[f]["fn"])
        pb, rb, f1b = compute_f1(cnt_b[f]["tp"], cnt_b[f]["fp"], cnt_b[f]["fn"])
        f1_list.append(f1)
        gain = f"+{(f1-f1b)*100:.1f}%" if f1 >= f1b else f"{(f1-f1b)*100:.1f}%"
        print(f"  {f:<22} {f1*100:>10.1f}%   {f1b*100:>10.1f}%   {gain:>7}")

    macro_f1 = round(sum(f1_list) / len(f1_list), 4) if f1_list else 0.0
    print(f"\n  Macro F1-Score (extraction)  : {macro_f1*100:.1f}%")

    alert_p, alert_r, alert_f1 = compute_f1(a_tp, a_fp, a_fn)
    print(f"\nPrecision des alertes financieres :")
    print(f"  TP={a_tp}  FP={a_fp}  FN={a_fn}  TN={a_tn}")
    print(f"  Precision alertes : {alert_p*100:.1f}%")
    print(f"  Rappel alertes    : {alert_r*100:.1f}%")
    print(f"  F1 alertes        : {alert_f1*100:.1f}%")

    print(f"\n{'='*40}")
    print(f"  RESUME POUR LE RAPPORT")
    print(f"{'='*40}")
    print(f"  F1-Score extraction  (Macro) : {macro_f1*100:.1f}%")
    print(f"  Precision alertes            : {alert_p*100:.1f}%")
    print(f"  F1 alertes                   : {alert_f1*100:.1f}%")
    print(f"{'='*40}\n")

    # Analyse d'erreurs automatique
    errors = []
    for row in details:
        bad_fields = [f for f, info in row["fields"].items() if not info["match"]]
        if bad_fields or row["alert_status"] in ("Alerte manquee (FN)", "Fausse alerte (FP)"):
            errors.append((row["file"], bad_fields, row["alert_status"]))
    print("Analyse d'erreurs :")
    if not errors:
        print("  Aucune erreur d'extraction ni d'alerte sur le jeu d'evaluation.")
    else:
        for fname, bad_fields, a_st in errors:
            print(f"  - {fname} : champs={bad_fields}, alerte={a_st}")
    print()

    # Sauvegarde du rapport JSON
    report = {
        "projet": "P33 EnergyInvoice Checker",
        "nb_factures": len(details),
        "nb_factures_verite_terrain": len(gt_entries),
        "factures_non_evaluees": failed,
        "macro_f1_extraction": macro_f1,
        "macro_f1_baseline": round(sum(compute_f1(cnt_b[f]["tp"], cnt_b[f]["fp"], cnt_b[f]["fn"])[2] for f in FIELDS) / len(FIELDS), 4),
        "alert_precision": alert_p,
        "alert_recall":    alert_r,
        "alert_f1":        alert_f1,
        "alert_counts":    {"TP": a_tp, "FP": a_fp, "FN": a_fn, "TN": a_tn},
        "per_field_model":    {f: dict(zip(["precision","recall","f1"], compute_f1(cnt[f]["tp"], cnt[f]["fp"], cnt[f]["fn"]))) for f in FIELDS},
        "per_field_baseline": {f: dict(zip(["precision","recall","f1"], compute_f1(cnt_b[f]["tp"], cnt_b[f]["fp"], cnt_b[f]["fn"]))) for f in FIELDS},
        "error_analysis": [{"file": fn, "mismatched_fields": bf, "alert_status": ast} for fn, bf, ast in errors],
        "details": details,
    }
    out = RESULTS_DIR / "evaluation_report.json"
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    with open(out, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
    print(f"  Rapport sauvegarde : {out}\n")


if __name__ == "__main__":
    run_evaluation()
