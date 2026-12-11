"""
Revalidation des factures STEG déjà en base, SANS OCR, à partir des valeurs enregistrées.

  python maintenance/revalider_steg.py --sauvegarde DOSSIER          # sauvegarde JSON des tables
  python maintenance/revalider_steg.py                               # simulation (rien n'est écrit)
  python maintenance/revalider_steg.py --appliquer                   # met à jour avertissements + statut

Facture STEG = financial_report.steg présent, vendeur STEG / Tunisienne, ou colonnes STEG
(« Puissance », « P.U.(3) ») dans les lignes enregistrées.
  - avec formulaire (steg.donnees) : contrôles de rubrique + champ par champ (mêmes règles que le PUT) ;
  - avec seulement les rubriques (steg.montants) : contrôles de rubrique ;
  - dans tous les cas : contrôles financiers génériques recalculés sur les lignes enregistrées.
Statut (règle du pipeline) : « valide » si score ≥ 0,90 et aucune alerte financière critique.
Les avertissements non financiers (champs manquants…) sont conservés tels quels.
"""
import argparse
import asyncio
import json
import sys
from datetime import datetime
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from sqlalchemy import text  # noqa: E402

from app.core.database import engine  # noqa: E402
from app.pipeline.extraction import steg_layout as SL  # noqa: E402
from app.pipeline.validation import FinancialReconciliator  # noqa: E402
from app.pipeline.validation.steg_rules import check_steg_controls, failed_as_warnings, score_controle  # noqa: E402

FINANCIERS = ("INVALID_TOTAL", "INVALID_SUBTOTAL", "INVALID_LINE_TOTAL")


def _json(o):
    if isinstance(o, Decimal):
        return float(o)
    if isinstance(o, datetime):
        return o.isoformat()
    return str(o)


def _val(cell):
    return cell.get("value") if isinstance(cell, dict) and "value" in cell else cell


def est_steg(f, lignes) -> bool:
    fin = (f["document_consensus"] or {}).get("financial_report") or {}
    if fin.get("steg"):
        return True
    v = (f["vendeur"] or "").upper()
    if "STEG" in v or "TUNISIENNE" in v:
        return True
    return any(any("puissance" in str(k).lower() or "p.u.(3)" in str(k).lower() for k in (l["donnees_brutes"] or {}))
               for l in lignes)


def generiques(f, lignes) -> list:
    rows = [{k: _val(v) for k, v in (l["donnees_brutes"] or {}).items()} for l in lignes]
    flat = {"invoice_number": f["numero_facture"], "invoice_date": f["date_facture"], "seller": f["vendeur"],
            "subtotal": float(f["sous_total"]) if f["sous_total"] is not None else None,
            "tax": float(f["taxe"]) if f["taxe"] is not None else None,
            "total": float(f["total"]) if f["total"] is not None else None,
            "items": rows, "table": {"rows": rows}}
    out = FinancialReconciliator(tolerance=0.05).reconcile_invoice(flat)
    warns = [w for w in out.get("validation_warnings", []) if w.get("code") in FINANCIERS]
    # Redevances fixes : HT = Puissance / Débit × mois × P.U. (règles STEG), pas qté × P.U.
    desc = [str(l["description"] or "") for l in lignes]
    return [w for w in warns if not (w["code"] == "INVALID_LINE_TOTAL" and isinstance(w.get("row_index"), int)
                                     and w["row_index"] < len(desc) and desc[w["row_index"]].startswith("Redevances fixes"))]


def steg(fin_steg: dict):
    """(contrôles, contrôles_champs, avertissements, nouveau financial_report.steg)."""
    if fin_steg.get("donnees"):
        d = fin_steg["donnees"]
        controles = check_steg_controls(SL.to_details(d))
        champs = SL.form_controls(d)
        codes = {c["code"] for c in controles}
        extra = [dict(c, code="STEG_CHAMP_" + c["champ"].upper().replace(".", "_"))
                 for c in champs if not c["ok"] and not SL.redundant_control(c, codes)]
        controles += extra
        return controles, failed_as_warnings(controles), {**fin_steg, "controles": controles, "controles_champs": champs}
    details = {**(fin_steg.get("montants") or {}), **(fin_steg.get("details") or {})}
    controles = check_steg_controls(details)
    return controles, failed_as_warnings(controles), {**fin_steg, "controles": controles}


async def main(args):
    async with engine.connect() as c:
        factures = (await c.execute(text("select * from factures order by id"))).mappings().all()
        lignes = (await c.execute(text("select * from lignes_facture order by facture_id, numero_ligne"))).mappings().all()
        if args.sauvegarde:
            docs = (await c.execute(text("select * from documents order by id"))).mappings().all()
            dst = Path(args.sauvegarde)
            dst.mkdir(parents=True, exist_ok=True)
            fn = dst / f"sauvegarde_{datetime.now():%Y%m%d_%H%M%S}.json"
            fn.write_text(json.dumps({"factures": [dict(x) for x in factures], "lignes_facture": [dict(x) for x in lignes],
                                      "documents": [dict(x) for x in docs]}, default=_json, ensure_ascii=False, indent=1),
                          encoding="utf-8")
            print(f"Sauvegarde : {fn} ({len(factures)} factures, {len(lignes)} lignes, {len(docs)} documents)")
            return

    par_facture = {}
    for l in lignes:
        par_facture.setdefault(l["facture_id"], []).append(l)

    changements, mises_a_jour = [], []
    for f in factures:
        ls = par_facture.get(f["id"], [])
        if not est_steg(f, ls):
            continue
        consensus = dict(f["document_consensus"] or {})
        fin = dict(consensus.get("financial_report") or {})
        warn = generiques(f, ls)
        n_ok = n_ver = None
        controles = []
        if fin.get("steg"):
            controles, steg_warn, fin["steg"] = steg(fin["steg"])
            if fin["steg"].get("donnees"):
                # même règle que le PUT : les rubriques STEG remplacent Σ lignes / HT + TVA = TTC
                warn = [w for w in warn if w["code"] == "INVALID_LINE_TOTAL"]
            warn += steg_warn
            n_ok = sum(1 for x in controles if x["ok"])
            n_ver = sum(1 for x in controles if x["ok"] is not None)
        autres = [w for w in (f["avertissements"] or [])
                  if w.get("code") not in FINANCIERS and not str(w.get("code", "")).startswith("STEG_")]
        nouveaux = autres + warn
        base = fin.get("score_extraction")
        if base is None:
            base = float(f["score_confiance"] or 0)
            fin["score_extraction"] = base
        generic_ko = len({w["code"] for w in warn if w["code"] in FINANCIERS})
        if controles:
            score = score_controle(base, controles, generic_ko)
        else:
            score = round(base * (len(FINANCIERS) - generic_ko) / len(FINANCIERS), 3)
        statut = "valide" if score >= 0.90 and not warn else "a_verifier"
        avant = [w.get("code") for w in (f["avertissements"] or []) if w.get("code") in FINANCIERS or str(w.get("code", "")).startswith("STEG_")]
        apres = [w["code"] for w in warn]
        changements.append((f["id"], f["document_id"], f["numero_facture"], f["statut_validation"], statut,
                            (float(f["score_confiance"] or 0), score), avant, apres,
                            f"{n_ok}/{n_ver}" if n_ver is not None else "—"))
        if statut != f["statut_validation"] or avant != apres or abs(score - float(f["score_confiance"] or 0)) > 1e-4 \
                or "score_extraction" not in ((f["document_consensus"] or {}).get("financial_report") or {}):
            consensus["financial_report"] = fin
            mises_a_jour.append((f["id"], statut, nouveaux, consensus, score))

    print(f"{'facture':>7} {'doc':>4}  {'numéro':<16} {'avant':<11} {'après':<11} {'score':<13} contrôles  alertes financières avant → après")
    for fid, doc, num, a, b, (s0, s1), av, ap, ctl in changements:
        mark = "  ← statut changé" if a != b else ""
        print(f"{fid:>7} {doc:>4}  {str(num):<16} {a:<11} {b:<11} {s0:.2f} → {s1:.2f}  {ctl:<9}  {av} → {ap}{mark}")

    if args.appliquer and mises_a_jour:
        async with engine.begin() as c:
            for fid, statut, warns, consensus, score in mises_a_jour:
                await c.execute(text("update factures set statut_validation=:s, avertissements=cast(:w as jsonb), "
                                     "document_consensus=cast(:c as jsonb), score_confiance=:sc where id=:i"),
                                {"s": statut, "sc": score, "w": json.dumps(warns, default=_json, ensure_ascii=False),
                                 "c": json.dumps(consensus, default=_json, ensure_ascii=False), "i": fid})
        print(f"{len(mises_a_jour)} facture(s) mise(s) à jour.")
    elif mises_a_jour:
        print(f"Simulation : {len(mises_a_jour)} facture(s) seraient mises à jour (relancer avec --appliquer).")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--appliquer", action="store_true")
    ap.add_argument("--sauvegarde", metavar="DOSSIER")
    asyncio.run(main(ap.parse_args()))
