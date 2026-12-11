"""
Évaluation du gabarit STEG appliqué aux positions OCR (production : steg_layout + steg_rules).

Entrées : 03_data/test_steg/facture_XXX.json (vérité terrain), labels.csv,
          03_data/test_steg/_cache_ocr_positions/*.json (produit par ocr_positions.py).
Sorties : 04_evaluation/steg/results/rapport_gabarit.md et details_gabarit.csv

    python 04_evaluation/steg/evaluate_gabarit.py
"""
import csv
import json
import logging
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "01_backend"))
logging.disable(logging.CRITICAL)
from app.pipeline.extraction import steg_layout as SL  # noqa: E402
from app.pipeline.validation.steg_rules import check_steg_controls  # noqa: E402

DATA = ROOT / "03_data" / "test_steg"
CACHE = DATA / "_cache_ocr_positions"
RES = Path(__file__).resolve().parent / "results"


def norm(v):
    if v is None:
        return None
    if isinstance(v, (int, float)):
        return round(float(v), 3)
    s = str(v).strip()
    try:
        return round(float(s), 3)
    except ValueError:
        return re.sub(r"\s+", " ", s).upper()


def get(d, path):
    for p in path.split("."):
        if d is None:
            return None
        d = d[int(p)] if isinstance(d, list) and p.isdigit() and int(p) < len(d) else (
            d.get(p) if isinstance(d, dict) else None)
    return d


def pairs(gt, x):
    """(champ, attendu, lu) pour chaque champ de la vérité terrain."""
    el = x["electricite"]["lignes"]
    first = next((l for l in el if l.get("index_nouveau") is not None), {})
    gz = (x["gaz"]["lignes"] or [{}])[0]
    out = [
        ("reference", re.sub(r"\D", "", gt["reference"]), re.sub(r"\D", "", x["entete"]["reference"] or "")),
        ("n_depannage", gt["n_depannage"], x["entete"]["n_depannage"]),
        ("district", gt["district"], x["entete"]["district"]),
        ("periode_du", gt["periode_du"], x["entete"]["periode_du"]),
        ("periode_au", gt["periode_au"], x["entete"]["periode_au"]),
        ("elec_compteur", gt["elec_compteur"], first.get("compteur")),
        ("puissance", gt["puissance"], first.get("puissance")),
        ("nb_mois", gt["nb_mois"], first.get("nb_mois")),
        ("elec_ancien", gt["elec_ancien"], first.get("index_ancien")),
        ("elec_nouveau", gt["elec_nouveau"], first.get("index_nouveau")),
        ("moyenne_mensuelle", gt["moyenne_mensuelle"], first.get("moyenne_mensuelle")),
    ]
    for i, l in enumerate(gt.get("elec_lignes") or []):
        xl = el[i] if i < len(el) else {}
        for k_gt, k_x in (("quantite", "quantite"), ("pu", "pu"), ("montant_ht", "montant_ht"), ("tva", "tva")):
            out.append((f"elec_ligne.{k_gt}", l.get(k_gt), xl.get(k_x)))
    red = gt.get("elec_redevance") or {}
    xr = (x["electricite"]["redevances"] or [{}])[0]
    for k in ("pu", "montant_ht", "tva"):
        out.append((f"elec_redevance.{k}", red.get(k), xr.get(k)))
    if gt.get("gaz"):
        g = gt["gaz"]
        for k_gt, k_x in (("compteur", "compteur"), ("debit", "puissance"), ("ancien", "index_ancien"),
                          ("nouveau", "index_nouveau"), ("qte", "quantite"), ("pu", "pu"), ("montant_ht", "montant_ht")):
            out.append((f"gaz.{k_gt}", g.get(k_gt), gz.get(k_x)))
    out += [
        ("total_electricite", gt["total_electricite"], x["electricite"]["total"]),
        ("total_gaz", gt["total_gaz"], x["gaz"]["total"]),
        ("total_conso_services", gt["total_conso_services"], x["total_conso_services"]),
        ("contribution_cl", get(gt, "taxes.contribution_cl.total"), x["taxes"]["contribution_cl"]["total"]),
        ("contribution_rtt", get(gt, "taxes.contribution_rtt"), x["taxes"]["contribution_rtt"]["total"]),
        ("fte_electricite", get(gt, "taxes.fte_electricite.total"), x["taxes"]["fte_electricite"]["total"]),
        ("fte_gaz", get(gt, "taxes.fte_gaz") or None, x["taxes"]["fte_gaz"]["total"]),
        ("tva", get(gt, "taxes.tva"), x["taxes"]["tva"]["total"]),
        ("total_taxes", gt["total_taxes"], x["taxes"]["total"]),
        ("montant_total", gt["montant_total"], x["montants"]["montant_total"]),
        ("arrieres", gt["arrieres"], x["montants"]["arrieres"]),
        ("paiements_prec", gt["paiements_prec"], x["montants"]["paiements_precedents"]),
        ("montant_a_payer", gt["montant_a_payer"], x["montants"]["montant_a_payer"]),
        ("montant_lettres", gt["montant_lettres"], x["montants"]["montant_lettres"]),
        ("date_limite", gt["date_limite"], x["montants"]["date_limite"]),
        ("date_prochaine_releve", gt["date_prochaine_releve"], x["montants"]["date_prochaine_releve"]),
        ("cle", gt["cle"], x["ccp"]["cle"]),
        ("client_ar", gt.get("client_ar"), x["entete"]["client_nom"]),
        ("adresse_ar", gt.get("adresse_ar"), x["entete"]["client_adresse"]),
    ]
    return [(c, a, b) for c, a, b in out if a not in (None, "")]


def main():
    labels = {r["fichier"].replace(".png", ""): r["anomalie"] for r in csv.DictReader(open(DATA / "labels.csv", encoding="utf-8"))}
    per_field, rows = {}, []
    tp = fp = tn = fn = 0
    for f in sorted(CACHE.glob("facture_*.json")):
        stem = f.stem
        gt = json.loads((DATA / f"{stem}.json").read_text(encoding="utf-8"))
        cache = json.loads(f.read_text(encoding="utf-8"))
        x = SL.parse_steg(SL.ocr_rows_to_words(cache["rows"]), source="ocr")
        ok_fields = 0
        prs = pairs(gt, x)
        wrong = []
        for c, a, b in prs:
            good = norm(a) == norm(b)
            per_field.setdefault(c, [0, 0])
            per_field[c][0] += good
            per_field[c][1] += 1
            ok_fields += good
            if not good:
                wrong.append(c)
        controles = check_steg_controls(SL.to_details(x))
        champs = SL.form_controls(x)
        codes = {c["code"] for c in controles}
        ko = [c["code"] for c in controles if c["ok"] is False] + \
             ["CHAMP:" + c["champ"] for c in champs if not c["ok"] and not SL.redundant_control(c, codes)]
        truth = labels.get(stem, "aucune") != "aucune"
        pred = bool(ko)
        tp += truth and pred
        fp += (not truth) and pred
        tn += (not truth) and not pred
        fn += truth and not pred
        rows.append({"facture": stem, "anomalie": labels.get(stem), "champs_ok": f"{ok_fields}/{len(prs)}",
                     "detectee": pred, "alertes": " ".join(ko), "champs_faux": " ".join(wrong),
                     "duree_ocr_s": cache.get("duration_s")})

    n = len(rows)
    RES.mkdir(exist_ok=True)
    with open(RES / "details_gabarit.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    tot_ok = sum(v[0] for v in per_field.values())
    tot = sum(v[1] for v in per_field.values())
    prec = tp / (tp + fp) if tp + fp else 0
    rec = tp / (tp + fn) if tp + fn else 0
    f1 = 2 * prec * rec / (prec + rec) if prec + rec else 0
    lines = [
        "# Évaluation — gabarit STEG appliqué aux positions OCR", "",
        f"Factures évaluées : **{n}** (OCR PaddleOCR mis en cache, gabarit `steg_layout.py`, contrôles `steg_rules.py` + champ par champ).", "",
        "## Lecture des champs", "",
        f"Exactitude globale : **{tot_ok}/{tot} = {100 * tot_ok / tot:.1f} %**", "",
        "| Champ | Exact | % |", "|---|---|---|",
    ]
    for c, (ok, t) in per_field.items():
        lines.append(f"| {c} | {ok}/{t} | {100 * ok / t:.0f} % |")
    lines += ["", "## Détection d'anomalies", "",
              f"TP {tp} · FP {fp} · TN {tn} · FN {fn}", "",
              f"Exactitude **{100 * (tp + tn) / n:.1f} %** · Précision **{100 * prec:.1f} %** · "
              f"Rappel **{100 * rec:.1f} %** · F1 **{100 * f1:.1f} %**", "",
              "| Facture | Anomalie attendue | Détectée | Alertes | Champs faux |", "|---|---|---|---|---|"]
    for r in rows:
        lines.append(f"| {r['facture']} | {r['anomalie']} | {'oui' if r['detectee'] else 'non'} | {r['alertes']} | {r['champs_faux']} |")
    (RES / "rapport_gabarit.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines[:8 + len(per_field) + 6]))


if __name__ == "__main__":
    main()
