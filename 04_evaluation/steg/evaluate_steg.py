"""
Évaluation du pipeline P33 sur le jeu de 50 factures STEG fictives (images PNG).

Trois évaluations :
  1. Lecture OCR brute  : chaque valeur du JSON de vérité terrain est-elle présente
                          dans le texte lu par PaddleOCR ?
  2. Extraction         : les champs produits par le pipeline (n° facture, client,
                          date, HT, taxes, TTC, lignes) sont-ils justes ?
  3. Détection          : l'anomalie signalée par le pipeline correspond-elle à labels.csv ?
     + Oracle           : le même module de détection (FinancialReconciliator) appliqué
                          directement aux valeurs du JSON, sans OCR.

Le code de production n'est pas modifié : le script appelle le pipeline tel quel.

Usage (depuis la racine du projet) :
    python 04_evaluation/steg/evaluate_steg.py                 # OCR (≈ 30 s/facture, mis en cache)
    python 04_evaluation/steg/evaluate_steg.py --limit 3       # essai rapide
    python 04_evaluation/steg/evaluate_steg.py --oracle-only   # règles seules, sans OCR
"""
import argparse
import asyncio
import csv
import json
import logging
import math
import re
import sys
import time
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "01_backend"))

DATA = ROOT / "03_data" / "test_steg"
CACHE = DATA / "_cache_ocr"
RESULTS = Path(__file__).resolve().parent / "results"
TOL = 0.01  # tolérance sur les montants (DT)

# Codes du FinancialReconciliator -> type d'anomalie du jeu de test (le plus proche)
CODE_TO_TYPE = {
    "INVALID_LINE_TOTAL": "montant_ht_faux",        # qté × P.U. ≠ montant de ligne
    "INVALID_SUBTOTAL": "total_electricite_faux",   # Σ lignes ≠ sous-total
    "INVALID_TOTAL": "montant_total_faux",          # sous-total + taxes ≠ total
}
CODE_PRIORITY = ["INVALID_LINE_TOTAL", "INVALID_SUBTOTAL", "INVALID_TOTAL"]
ALL_TYPES = [
    "index_decroissant", "quantite_incoherente", "montant_ht_faux", "total_electricite_faux",
    "tva_fausse", "contribution_cl_fausse", "total_taxes_faux", "montant_total_faux",
    "montant_a_payer_faux", "dates_incoherentes", "pic_consommation",
]


# ═══════════════════════════════════════════════════════════════════════
# Normalisation
# ═══════════════════════════════════════════════════════════════════════
def to_num(v):
    """Nombre depuis une valeur extraite ('1 234,500', '174.400', 174.4) ; None sinon."""
    if v is None or isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return float(v)
    s = str(v).strip().replace(" ", " ")
    s = re.sub(r"(?<=\d) (?=\d{3}\b)", "", s)
    s = re.sub(r"[^\d,.\-+]", "", s)
    if not s:
        return None
    if "," in s and "." in s:
        s = s.replace(",", "") if s.rfind(".") > s.rfind(",") else s.replace(".", "").replace(",", ".")
    else:
        s = s.replace(",", ".")
    try:
        return float(s)
    except ValueError:
        return None


def num_eq(a, b, tol=TOL):
    a, b = to_num(a), to_num(b)
    return a is not None and b is not None and abs(a - b) <= tol + 1e-9


def norm_txt(s):
    return re.sub(r"[\s‏‎،,:]+", "", str(s or "")).lower()


def digits(s):
    return re.sub(r"\D", "", str(s or ""))


def to_iso(s):
    """'20/10/2026', '2026-10-20', '20-10-2026' -> '2026-10-20'."""
    if not s:
        return None
    s = str(s).strip()
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%d.%m.%Y", "%Y/%m/%d"):
        try:
            return datetime.strptime(s[:10], fmt).strftime("%Y-%m-%d")
        except ValueError:
            pass
    return None


# ═══════════════════════════════════════════════════════════════════════
# Vérité terrain -> liste de champs à lire
# ═══════════════════════════════════════════════════════════════════════
SKIP_KEYS = {"anomalie", "historique_moyenne_mensuelle"}


def flatten_gt(d, prefix=""):
    """Aplatis le JSON : listes -> 'elec_lignes.montant_ht' (une entrée par élément)."""
    out = []
    for k, v in d.items():
        if k in SKIP_KEYS or k.startswith("historique"):
            continue
        key = f"{prefix}{k}"
        if isinstance(v, dict):
            out += flatten_gt(v, key + ".")
        elif isinstance(v, list):
            for item in v:
                out += flatten_gt(item, key + ".") if isinstance(item, dict) else [(key, item)]
        elif v is not None:
            out.append((key, v))
    return out


def discriminant(value):
    """Une valeur trop courte (ex. 4 mois, TVA 19 %) se retrouve partout dans le texte : non évaluée."""
    if isinstance(value, (int, float)):
        if value == 0:
            return False
        return not (float(value).is_integer() and abs(value) < 100)
    return len(norm_txt(value)) >= 3


def ocr_index(ocr_texts):
    """Index des nombres lus : chaque bloc OCR séparément (ne pas fusionner '7' et '174.400')."""
    joined = " ".join(ocr_texts)
    nums = set()
    for text in ocr_texts:
        for tok in re.findall(r"[-+]?\d+(?:[.,]\d+)?", text):
            n = to_num(tok)
            if n is not None:
                nums.update({round(n, 3), round(abs(n), 3)})
    return {"nums": nums, "txt": norm_txt(joined), "digits": digits(joined)}


def present_in_ocr(value, idx):
    if isinstance(value, (int, float)):
        v = round(float(value), 3)
        return any(abs(v - n) <= 0.0005 for n in idx["nums"]) or (
            float(value).is_integer() and str(int(value)) in idx["digits"])
    s = str(value)
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", s):
        return s in idx["txt"] or s.replace("-", "") in idx["digits"]
    if re.fullmatch(r"[\d\s]+", s):
        return digits(s) in idx["digits"]
    return norm_txt(s) in idx["txt"]


# ═══════════════════════════════════════════════════════════════════════
# Pipeline (OCR) et oracle (JSON)
# ═══════════════════════════════════════════════════════════════════════
async def run_pipeline(png: Path):
    """Appelle le pipeline de production ; conserve aussi le texte OCR brut (mis en cache)."""
    cache_file = CACHE / (png.stem + ".json")
    if cache_file.exists():
        return json.loads(cache_file.read_text(encoding="utf-8"))
    from app.pipeline.engines.ppocr_pipeline import PPOCRPipeline
    pipe = PPOCRPipeline()
    t0 = time.perf_counter()
    lineage, ocr_rows, engine, endpoint = await pipe._run_ocr(str(png), png.read_bytes())
    res = pipe._finalize(lineage, ocr_rows, engine, endpoint, t0)
    out = {
        "duration_s": round(time.perf_counter() - t0, 1),
        "ocr_texts": [r.get("text", "") for r in ocr_rows],
        "invoice_number": res.invoice_number, "invoice_date": res.invoice_date,
        "seller": res.seller, "client": res.client,
        "subtotal": res.subtotal, "tax": res.tax, "total": res.total,
        "items": [{k: getattr(c, "value", c) for k, c in row.items()} for row in res.items],
        "validation_status": res.validation_status,
        "confidence": res.confidence,
        "warnings": res.warnings,
    }
    CACHE.mkdir(parents=True, exist_ok=True)
    cache_file.write_text(json.dumps(out, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    return out


def oracle_flat(gt):
    """Facture JSON -> dictionnaire attendu par FinancialReconciliator (même schéma que le pipeline)."""
    items = []

    def add(desc, qty, pu, amount, tva=None):
        items.append({"description": desc, "qty": qty, "unit_price": pu, "amount": amount, "vat_rate": tva})

    for i, l in enumerate(gt.get("elec_lignes") or []):
        add(f"Électricité tranche {i + 1}", l["quantite"], l["pu"], l["montant_ht"], l.get("tva"))
    r = gt.get("elec_redevance")
    if r:
        add("Redevances fixes électricité", (gt.get("puissance") or 1) * r["mois"], r["pu"], r["montant_ht"], r.get("tva"))
    g = gt.get("gaz")
    if g:
        add("Gaz", g["qte"], g["pu"], g["montant_ht"], g.get("tva"))
        rg = gt.get("gaz_redevance")
        if rg:
            add("Redevances fixes gaz", rg["mois"], rg["pu"], rg["montant_ht"], rg.get("tva"))
    if gt.get("total_services"):
        add("Services", 1, gt["total_services"], gt["total_services"])
    return {
        "invoice_number": gt.get("reference"), "invoice_date": gt.get("periode_au"),
        "seller": "STEG", "client": gt.get("client_ar"),
        "subtotal": gt.get("total_conso_services"), "tax": gt.get("total_taxes"),
        "total": gt.get("montant_total"),
        "items": items, "table": {"rows": items},
    }


def detection(warnings):
    """Codes financiers levés -> (anomalie détectée ?, type prédit, codes)."""
    codes = sorted({w.get("code") for w in warnings if w.get("code") in CODE_TO_TYPE})
    for c in CODE_PRIORITY:
        if c in codes:
            return True, CODE_TO_TYPE[c], codes
    return False, "aucune", codes


# ═══════════════════════════════════════════════════════════════════════
# Évaluation d'une facture
# ═══════════════════════════════════════════════════════════════════════
def eval_extraction(gt, out):
    """Champs produits par le pipeline vs vérité terrain. Retourne {champ: bool}."""
    exp_amounts = [l["montant_ht"] for l in gt.get("elec_lignes") or []]
    if gt.get("elec_redevance"):
        exp_amounts.append(gt["elec_redevance"]["montant_ht"])
    if gt.get("gaz"):
        exp_amounts.append(gt["gaz"]["montant_ht"])
        if gt.get("gaz_redevance"):
            exp_amounts.append(gt["gaz_redevance"]["montant_ht"])
    def line_amount(it):
        # clé produite par l'OCR : 'Montant HT(4)' ; par l'extracteur STEG : 'amount'
        for k, v in it.items():
            if any(w in k.lower() for w in ("montant", "amount")):
                return to_num(v)
        return None
    got_amounts = [line_amount(it) for it in out["items"]]
    found = sum(1 for a in exp_amounts if any(num_eq(a, g) for g in got_amounts if g is not None))
    seller = norm_txt(out.get("seller"))
    return {
        "n_facture (reference)": digits(out.get("invoice_number")) == digits(gt.get("reference")) and digits(gt.get("reference")) != "",
        "vendeur (STEG)": "steg" in seller or "tunisiennedel" in seller,
        "client (client_ar)": bool(out.get("client")) and norm_txt(out["client"]) == norm_txt(gt.get("client_ar")),
        "date (periode_au)": to_iso(out.get("invoice_date")) == gt.get("periode_au"),
        "sous_total HT (14)": num_eq(out.get("subtotal"), gt.get("total_conso_services")),
        "taxes (15)": num_eq(out.get("tax"), gt.get("total_taxes")),
        "total TTC (16)": num_eq(out.get("total"), gt.get("montant_total")),
        "lignes (montants HT)": bool(exp_amounts) and found == len(exp_amounts),
    }, (found, len(exp_amounts))


def metrics(pairs):
    """pairs = [(attendu_anomalie: bool, prédit_anomalie: bool)]"""
    tp = sum(1 for e, p in pairs if e and p)
    fp = sum(1 for e, p in pairs if not e and p)
    fn = sum(1 for e, p in pairs if e and not p)
    tn = sum(1 for e, p in pairs if not e and not p)
    n = len(pairs) or 1
    prec = tp / (tp + fp) if tp + fp else 0.0
    rec = tp / (tp + fn) if tp + fn else 0.0
    f1 = 2 * prec * rec / (prec + rec) if prec + rec else 0.0
    return {"TP": tp, "FP": fp, "FN": fn, "TN": tn, "accuracy": (tp + tn) / n,
            "precision": prec, "recall": rec, "f1": f1}


def confusion_md(rows, key_pred, preds=None):
    preds = preds or (["aucune"] + sorted(set(CODE_TO_TYPE.values())))
    expected = ["aucune"] + ALL_TYPES
    mat = defaultdict(Counter)
    for r in rows:
        mat[r["anomalie_attendue"]][r[key_pred]] += 1
    head = "| attendu \\ détecté | " + " | ".join(preds) + " | type exact |\n"
    head += "|---|" + "---:|" * len(preds) + "---:|\n"
    lines = []
    for e in expected:
        tot = sum(mat[e].values())
        if not tot:
            continue
        exact = mat[e][e]
        lines.append(f"| {e} ({tot}) | " + " | ".join(str(mat[e][p] or "·") for p in preds) + f" | {exact}/{tot} |")
    return head + "\n".join(lines)


def pct(x):
    return f"{100 * x:.1f} %"


# ═══════════════════════════════════════════════════════════════════════
# Programme principal
# ═══════════════════════════════════════════════════════════════════════
async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--oracle-only", action="store_true")
    ap.add_argument("--cached-only", action="store_true", help="seulement les factures déjà passées par l'OCR")
    args = ap.parse_args()
    logging.disable(logging.CRITICAL)

    from app.pipeline.validation import FinancialReconciliator
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from regles_steg_proposees import check_steg
    reconciliator = FinancialReconciliator(tolerance=TOL)

    labels = {}
    with open(DATA / "labels.csv", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            labels[row["fichier"]] = row["anomalie"].strip()
    files = sorted(labels)
    if args.cached_only:
        files = [f for f in files if (CACHE / (Path(f).stem + ".json")).exists()]
    if args.limit:
        files = files[: args.limit]

    rows, ocr_field_stats, extr_stats = [], defaultdict(lambda: [0, 0]), defaultdict(lambda: [0, 0])
    for i, fname in enumerate(files, 1):
        png = DATA / fname
        gt = json.loads(png.with_suffix(".json").read_text(encoding="utf-8"))
        expected = labels[fname]

        rec = reconciliator.reconcile_invoice(oracle_flat(gt))
        o_det, o_type, o_codes = detection(rec.get("validation_warnings", []))
        proto = check_steg(gt)
        row = {
            "fichier": fname, "anomalie_attendue": expected,
            "oracle_detecte": o_det, "oracle_type": o_type, "oracle_codes": " ".join(o_codes),
            "proto_detecte": bool(proto), "proto_type": proto[0] if proto else "aucune",
        }

        if not args.oracle_only:
            out = await run_pipeline(png)
            p_det, p_type, p_codes = detection(out["warnings"])

            idx = ocr_index(out["ocr_texts"])
            mal_lus, n_eval, n_ok = [], 0, 0
            for key, val in flatten_gt(gt):
                if not discriminant(val):
                    continue
                ok = present_in_ocr(val, idx)
                ocr_field_stats[key][0] += ok
                ocr_field_stats[key][1] += 1
                n_eval += 1
                n_ok += ok
                if not ok:
                    mal_lus.append(key)

            extr, (lf, lt) = eval_extraction(gt, out)
            for k, ok in extr.items():
                extr_stats[k][0] += ok
                extr_stats[k][1] += 1
            row.update({
                "pipeline_detecte": p_det, "pipeline_type": p_type, "pipeline_codes": " ".join(p_codes),
                "statut_pipeline": out["validation_status"],
                "lecture_ocr": round(n_ok / n_eval, 3) if n_eval else 0.0,
                "champs_ocr_mal_lus": " ".join(sorted(set(mal_lus))),
                "champs_extraits_faux": " | ".join(k for k, ok in extr.items() if not ok),
                "lignes_trouvees": f"{lf}/{lt}",
                "temps_s": out["duration_s"],
            })
            print(f"[{i:2d}/{len(files)}] {fname} {out['duration_s']:5.1f}s lecture={row['lecture_ocr']:.0%} "
                  f"attendu={expected:22s} pipeline={p_type:22s} oracle={o_type}", flush=True)
        rows.append(row)

    write_reports(rows, ocr_field_stats, extr_stats, args.oracle_only)


def write_reports(rows, ocr_field_stats, extr_stats, oracle_only):
    RESULTS.mkdir(parents=True, exist_ok=True)
    cols = list(rows[0].keys())
    with open(RESULTS / "details_par_facture.csv", "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=cols, delimiter=";")
        w.writeheader()
        w.writerows(rows)

    n = len(rows)
    n_anom = sum(1 for r in rows if r["anomalie_attendue"] != "aucune")
    md = [f"# Évaluation du pipeline P33 sur le jeu STEG fictif ({n} factures)\n",
          f"Généré le {datetime.now():%Y-%m-%d %H:%M} par `04_evaluation/steg/evaluate_steg.py`. "
          f"{n - n_anom} factures normales, {n_anom} avec une anomalie. Tolérance montants : ±{TOL} DT.\n"]

    if not oracle_only:
        tot_ok = sum(v[0] for v in ocr_field_stats.values())
        tot = sum(v[1] for v in ocr_field_stats.values())
        temps = [r["temps_s"] for r in rows]
        md += ["## 1. Lecture OCR brute (PaddleOCR)\n",
               "Une valeur est « lue » si elle apparaît dans le texte renvoyé par l'OCR, quel que soit "
               "l'endroit. Les valeurs non discriminantes (entiers < 100, zéros) sont ignorées.\n",
               f"**Taux global de lecture : {pct(tot_ok / tot if tot else 0)}** ({tot_ok}/{tot} valeurs) · "
               f"temps moyen {sum(temps) / len(temps):.1f} s/facture.\n",
               "| Champ | Lus | Taux |", "|---|---:|---:|"]
        for k, (ok, t) in sorted(ocr_field_stats.items(), key=lambda kv: kv[1][0] / kv[1][1]):
            md.append(f"| `{k}` | {ok}/{t} | {pct(ok / t)} |")

        ext_ok = sum(v[0] for v in extr_stats.values())
        ext_tot = sum(v[1] for v in extr_stats.values())
        md += ["\n## 2. Extraction par le pipeline\n",
               "Champs que le pipeline produit réellement, comparés à la vérité terrain.\n",
               f"**Taux global : {pct(ext_ok / ext_tot if ext_tot else 0)}**\n",
               "| Champ du pipeline (champ JSON) | Justes | Taux |", "|---|---:|---:|"]
        for k, (ok, t) in sorted(extr_stats.items(), key=lambda kv: kv[1][0] / kv[1][1]):
            md.append(f"| {k} | {ok}/{t} | {pct(ok / t)} |")
        md.append("\nLes autres champs du JSON (index, taxes détaillées, arriérés, montant à payer, dates "
                  "limite/relevé, clé…) ne sont **pas extraits** par le pipeline actuel.\n")

    def det_section(title, key_det, key_type, num, preds=None):
        m = metrics([(r["anomalie_attendue"] != "aucune", r[key_det]) for r in rows])
        typ_ok = sum(1 for r in rows if r["anomalie_attendue"] != "aucune" and r[key_type] == r["anomalie_attendue"])
        out = [f"\n## {num}. {title}\n",
               "| Accuracy | Précision | Rappel | F1 | TP | FP | FN | TN | Type exact |",
               "|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
               f"| {pct(m['accuracy'])} | {pct(m['precision'])} | {pct(m['recall'])} | {pct(m['f1'])} | "
               f"{m['TP']} | {m['FP']} | {m['FN']} | {m['TN']} | {typ_ok}/{n_anom} |\n",
               "Matrice de confusion par type (lignes : attendu ; colonnes : type déduit du code levé "
               "`INVALID_LINE_TOTAL`→montant_ht_faux, `INVALID_SUBTOTAL`→total_electricite_faux, "
               "`INVALID_TOTAL`→montant_total_faux) :\n",
               confusion_md(rows, key_type, preds)]
        return out

    if not oracle_only:
        md += det_section("Détection d'anomalies — pipeline complet (image → OCR → règles)",
                          "pipeline_detecte", "pipeline_type", 3)
        st = Counter(r["statut_pipeline"] for r in rows)
        md.append(f"\nStatut affiché à l'utilisateur : {dict(st)} (le statut `a_verifier` est aussi "
                  f"déclenché par un score d'extraction < 90 %, pas seulement par une anomalie).\n")
    md += det_section("Oracle — règles de détection appliquées directement au JSON (sans OCR)",
                      "oracle_detecte", "oracle_type", 4 if not oracle_only else 1)

    md += det_section("Oracle avec les règles STEG proposées (prototype `regles_steg_proposees.py`, hors production)",
                      "proto_detecte", "proto_type", 5 if not oracle_only else 2,
                      preds=["aucune"] + ALL_TYPES)
    md.append("\nLe type `pic_consommation` n'est détecté que parce que le JSON de cette facture contient "
              "`historique_moyenne_mensuelle` ; en production il faudrait l'historique du client en base.\n")

    (RESULTS / "rapport_evaluation.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    print(f"\nRapport : {RESULTS / 'rapport_evaluation.md'}\nCSV     : {RESULTS / 'details_par_facture.csv'}")


if __name__ == "__main__":
    asyncio.run(main())
