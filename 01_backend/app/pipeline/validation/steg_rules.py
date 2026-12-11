# File: backend/app/pipeline/validation/steg_rules.py
"""
Contrôles de cohérence propres aux factures STEG.

Complètent les trois contrôles génériques (ligne, Σ lignes = HT, HT + taxes = TTC)
avec les règles de calcul de la facture STEG, rubrique par rubrique :

  index        quantité = nouveau − ancien, et nouveau ≥ ancien
  (11)         Total Électricité = Σ lignes électricité (consommation + redevances)
  (12)         Total Gaz = Σ lignes gaz
  (14)         Total Consommation & Services = (11) + (12) + (13)
  (6)–(9)      Contribution CL, RTT, FTE électricité / gaz = Qté × P.U. imprimé (millimes ÷ 1000)
  (10)         TVA = Σ montant HT × taux de la ligne
  (15)         TOTAL TAXES = (6) + (7) + (8) + (9) + (10)
  (16)         MONTANT TOTAL = (14) + (15)
  (19)         Montant à payer = partie entière de (16) + (17) + (18), au minimum 0
  dates        début de période < fin de période < date limite de paiement

Entrée : le dictionnaire `details` produit par steg_extractor.extract_steg.
Sortie : une liste de contrôles {code, libelle, regle, attendu, lu, ok}
(ok = None quand une donnée manque et que le contrôle n'est pas vérifiable).
"""
import math
from datetime import date
from typing import Optional

TOL = 0.01  # DT (1 centime ; la facture est imprimée au millime)


def _num(v) -> Optional[float]:
    try:
        return None if v is None else float(v)
    except (TypeError, ValueError):
        return None


def _ctrl(code, libelle, regle, attendu, lu, tol=TOL):
    a, b = _num(attendu), _num(lu)
    ok = None if (a is None or b is None) else abs(a - b) <= tol + 1e-9
    return {"code": code, "libelle": libelle, "regle": regle,
            "attendu": None if a is None else round(a, 3),
            "lu": None if b is None else round(b, 3), "ok": ok}


def _date(s):
    try:
        return date.fromisoformat(s)
    except (TypeError, ValueError):
        return None


def check_steg_controls(d: dict) -> list:
    controls = []

    # Index des compteurs : seulement sur une FACTURE SUR RELEVE. Une facture intermédiaire ou
    # estimative n'a pas d'index relevé (quantité estimée) : contrôle non vérifiable.
    releve = facture_sur_releve(d.get("type_facture"))
    for ix in d.get("index") or []:
        if not releve:
            controls.append({"code": "STEG_QUANTITE_INDEX", "libelle": f"Quantité {ix['libelle']}",
                             "regle": f"non vérifiable ({str(d.get('type_facture')).lower()} : index non relevé)",
                             "attendu": None, "lu": ix["qte"], "ok": None})
        elif ix["nouveau"] < ix["ancien"]:
            controls.append({"code": "STEG_INDEX_DECROISSANT", "libelle": f"Index {ix['libelle']}",
                             "regle": "nouveau ≥ ancien", "attendu": ix["ancien"], "lu": ix["nouveau"], "ok": False})
        else:
            controls.append(_ctrl("STEG_QUANTITE_INDEX", f"Quantité {ix['libelle']}", "qté = nouveau − ancien",
                                  ix["nouveau"] - ix["ancien"], ix["qte"], tol=0))

    # Totaux de rubriques
    controls.append(_ctrl("STEG_TOTAL_ELECTRICITE", "Total Électricité (11)", "Σ lignes électricité",
                          d.get("somme_lignes_elec"), d.get("total_electricite")))
    if d.get("total_gaz") or d.get("somme_lignes_gaz"):
        controls.append(_ctrl("STEG_TOTAL_GAZ", "Total Gaz (12)", "Σ lignes gaz",
                              d.get("somme_lignes_gaz"), d.get("total_gaz")))
    t11, t12, t13 = (_num(d.get(k)) for k in ("total_electricite", "total_gaz", "total_services"))
    controls.append(_ctrl("STEG_TOTAL_CONSO", "Total Consommation & Services (14)", "(11) + (12) + (13)",
                          None if t11 is None else t11 + (t12 or 0) + (t13 or 0), d.get("total_conso_services")))

    # Taxes (6) à (9) : Total = Qté × P.U. imprimés sur la facture (P.U. en millimes ÷ 1000).
    # Aucun taux fixe : un P.U. absent rend le contrôle non vérifiable.
    det = d.get("taxes_detail") or {}
    for key, code, libelle in (("contribution_cl", "STEG_CONTRIBUTION_CL", "Contribution CL (6)"),
                               ("contribution_rtt", "STEG_CONTRIBUTION_RTT", "Contribution RTT (7)"),
                               ("fte_electricite", "STEG_FTE_ELECTRICITE", "FTE Électricité (8)"),
                               ("fte_gaz", "STEG_FTE_GAZ", "FTE Gaz (9)")):
        t = det.get(key) or {}
        q, pu = _num(t.get("qte")), _num(t.get("pu"))
        if key.startswith("fte") and (d.get("fte_prorata") or q is None):
            # FTE au prorata ancien / nouveau tarif (art. 51 LF 2024) ou Qté non imprimée
            if pu is not None or _num(d.get(key)):
                controls.append({"code": code, "libelle": libelle, "attendu": None, "lu": _num(d.get(key)), "ok": None,
                                 "regle": "non vérifiable (prorata)" if d.get("fte_prorata") else "non vérifiable (Qté non imprimée, prorata possible)"})
            continue
        if q is None and pu is not None and key == "contribution_cl":
            q = _num(d.get("elec_qte"))   # quantité non imprimée : kWh facturés (lignes à P.U. > 0)
        if pu is None:
            continue
        controls.append(_ctrl(code, libelle, "Qté × P.U. imprimé (millimes ÷ 1000)",
                              None if q is None else q * pu / 1000, d.get(key)))
    bases = d.get("bases_tva") or []
    controls.append(_ctrl("STEG_TVA", "TVA (10)", "Σ montant HT × taux de la ligne",
                          sum(ht * taux / 100 for ht, taux in bases) if bases else None, d.get("tva_seule")))
    parts = [d.get(k) for k in ("contribution_cl", "contribution_rtt", "fte_electricite", "fte_gaz", "tva_seule")]
    controls.append(_ctrl("STEG_TOTAL_TAXES", "TOTAL TAXES (15)", "(6) + (7) + (8) + (9) + (10)",
                          None if d.get("tva_seule") is None else sum(_num(p) or 0 for p in parts), d.get("total_taxes")))

    # Montants finaux
    t14, t15 = _num(d.get("total_conso_services")), _num(d.get("total_taxes"))
    controls.append(_ctrl("STEG_MONTANT_TOTAL", "MONTANT TOTAL (16)", "(14) + (15)",
                          None if (t14 is None or t15 is None) else t14 + t15, d.get("montant_total")))
    t16, t17, t18 = (_num(d.get(k)) for k in ("montant_total", "arrieres", "paiements_precedents"))
    du = None if t16 is None else t16 + (t17 or 0) + (t18 or 0)
    controls.append(_ctrl("STEG_MONTANT_A_PAYER", "Montant à payer (19)",
                          "partie entière de (16) + Arriérés (17) + Paiements précédents (18)",
                          None if du is None else max(0, math.floor(du + 1e-9)), d.get("montant_a_payer")))

    # Dates
    p_du, p_au, lim = _date(d.get("periode_du")), _date(d.get("periode_au")), _date(d.get("date_limite"))
    if p_du and p_au:
        ok = p_du < p_au and (lim is None or p_au < lim)
        controls.append({"code": "STEG_DATES", "libelle": "Dates", "regle": "début < fin de période < date limite",
                         "attendu": None, "lu": f"{d.get('periode_du')} → {d.get('periode_au')} · limite {d.get('date_limite') or '—'}",
                         "ok": ok})
    return controls


def facture_sur_releve(type_facture) -> bool:
    """Le contrôle « qté = nouveau − ancien » ne s'applique qu'à une FACTURE SUR RELEVE
    (type inconnu : appliqué). INTERMEDIAIRE / ESTIMATIVE : quantité estimée, index non relevé."""
    t = (type_facture or "").upper()
    return not t or "RELEVE" in t or not any(m in t for m in ("INTERMEDIAIRE", "ESTIMATI", "FORFAIT"))


def score_controle(score, controls: list, generiques_ko: int = 0):
    """Score affiché : un score d'extraction ne peut pas valoir 100 % avec des anomalies.
    score × (contrôles conformes / contrôles vérifiables) ; les non vérifiables ne comptent pas."""
    if score is None:
        return None
    ver = [c for c in controls if c.get("ok") is not None]
    n_ok = sum(1 for c in ver if c["ok"])
    n_ver = len(ver) + generiques_ko
    return round(float(score) * n_ok / n_ver, 3) if n_ver else round(float(score), 3)  # colonne NUMERIC(4,3)


def failed_as_warnings(controls: list) -> list:
    """Contrôles en échec -> avertissements au format du FinancialReconciliator."""
    return [{
        "severity": "CRITICAL", "code": c["code"], "field": c["libelle"], "row_index": None,
        "message": f"{c['libelle']} : {c['regle']} → attendu {c['attendu']}, lu {c['lu']}"
        if c["attendu"] is not None else f"{c['libelle']} incohérentes ({c['lu']})",
    } for c in controls if c["ok"] is False]
