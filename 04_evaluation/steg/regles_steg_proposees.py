"""
PROTOTYPE (hors production) : règles de cohérence propres aux factures STEG.

Sert à mesurer, sur la vérité terrain, ce que gagnerait le module de détection si
ces règles y étaient ajoutées. Le code de production n'est pas modifié.

Chaque règle renvoie le type d'anomalie du jeu de test qu'elle détecte. Elles sont
évaluées dans l'ordre « cause racine d'abord » : une ligne fausse rend aussi le total
(11) incohérent, mais c'est la ligne qui est signalée en premier.
"""
import math
from datetime import date

TOL = 0.01
PIC_RATIO = 2.0  # moyenne mensuelle > 2 × moyenne historique


def _eq(a, b, tol=TOL):
    return a is not None and b is not None and abs(float(a) - float(b)) <= tol + 1e-9


def _d(s):
    try:
        return date.fromisoformat(s)
    except (TypeError, ValueError):
        return None


def check_steg(f: dict) -> list:
    """Retourne la liste ordonnée des types d'anomalie détectés sur une facture STEG (champs du JSON)."""
    found = []
    lignes = f.get("elec_lignes") or []
    red = f.get("elec_redevance") or {}
    gaz = f.get("gaz")
    red_g = f.get("gaz_redevance") or {}
    tx = f.get("taxes") or {}

    # 1. Index : nouveau > ancien (électricité et gaz)
    if f.get("elec_nouveau") is not None and f.get("elec_ancien") is not None and f["elec_nouveau"] <= f["elec_ancien"]:
        found.append("index_decroissant")
    elif gaz and gaz.get("nouveau") is not None and gaz["nouveau"] <= gaz["ancien"]:
        found.append("index_decroissant")

    # 2. Quantité facturée = nouveau − ancien = Σ quantités des tranches
    if "index_decroissant" not in found and f.get("elec_nouveau") is not None:
        conso = f["elec_nouveau"] - f["elec_ancien"]
        if sum(l["quantite"] for l in lignes) != conso or (f.get("elec_qte") is not None and f["elec_qte"] != conso):
            found.append("quantite_incoherente")
    if gaz and gaz.get("nouveau") is not None and gaz["nouveau"] > gaz["ancien"] and gaz["qte"] != gaz["nouveau"] - gaz["ancien"]:
        found.append("quantite_incoherente")

    # 3. Montant de chaque ligne = qté × P.U. ; redevances = puissance × mois × 0,700 (élec), mois × 0,600 (gaz)
    bad_line = any(not _eq(round(l["quantite"] * l["pu"], 3), l["montant_ht"]) for l in lignes)
    if red and f.get("puissance") and not _eq(round(f["puissance"] * red["mois"] * red["pu"], 3), red["montant_ht"]):
        bad_line = True
    if gaz and not _eq(round(gaz["qte"] * gaz["pu"], 3), gaz["montant_ht"]):
        bad_line = True
    if red_g and gaz and not _eq(round(red_g["mois"] * red_g["pu"], 3), red_g["montant_ht"]):
        bad_line = True
    if bad_line:
        found.append("montant_ht_faux")

    # 4. Totaux de rubrique : (11) = Σ élec + redevance ; (12) = gaz + redevance ; (14) = (11)+(12)+(13)
    t11 = sum(l["montant_ht"] for l in lignes) + red.get("montant_ht", 0)
    if not _eq(t11, f.get("total_electricite")):
        found.append("total_electricite_faux")
    t12 = (gaz["montant_ht"] + red_g.get("montant_ht", 0)) if gaz else 0.0
    if not _eq(t12, f.get("total_gaz") or 0) or not _eq(
            (f.get("total_electricite") or 0) + (f.get("total_gaz") or 0) + (f.get("total_services") or 0),
            f.get("total_conso_services")):
        found.append("total_electricite_faux")  # le jeu de test n'a pas de type « total_14_faux »

    # 5. TVA (10) = Σ montant HT × taux de la ligne
    tva_lignes = [(l["montant_ht"], l["tva"]) for l in lignes] + ([(red["montant_ht"], red["tva"])] if red else [])
    if gaz:
        tva_lignes.append((gaz["montant_ht"], gaz["tva"]))
        if red_g:
            tva_lignes.append((red_g["montant_ht"], red_g["tva"]))
    tva_calc = sum(m * t / 100 for m, t in tva_lignes)
    if tx.get("tva") is not None and not _eq(tva_calc, tx["tva"], 0.02):
        found.append("tva_fausse")

    # 6. Contribution CL (6) = quantité élec × 0,005
    cl = (tx.get("contribution_cl") or {}).get("total")
    if cl is not None and f.get("elec_qte") is not None and not _eq(cl, f["elec_qte"] * 0.005):
        found.append("contribution_cl_fausse")

    # 7. (15) = CL + RTT + FTE élec + FTE gaz + TVA
    parts = [cl, tx.get("contribution_rtt"), (tx.get("fte_electricite") or {}).get("total"), tx.get("fte_gaz"), tx.get("tva")]
    if f.get("total_taxes") is not None and not _eq(sum(p or 0 for p in parts), f["total_taxes"]):
        found.append("total_taxes_faux")

    # 8. (16) = (14) + (15)
    if not _eq((f.get("total_conso_services") or 0) + (f.get("total_taxes") or 0), f.get("montant_total")):
        found.append("montant_total_faux")

    # 9. (19) = partie entière de (16) + (17) + (18)
    if f.get("montant_a_payer") is not None and f.get("montant_total") is not None:
        du = f["montant_total"] + (f.get("arrieres") or 0) + (f.get("paiements_prec") or 0)
        if not _eq(max(0, math.floor(du + 1e-9)), f["montant_a_payer"]):
            found.append("montant_a_payer_faux")

    # 10. Dates : du < au < date limite
    du_, au_, lim = _d(f.get("periode_du")), _d(f.get("periode_au")), _d(f.get("date_limite"))
    if (du_ and au_ and au_ <= du_) or (au_ and lim and lim <= au_):
        found.append("dates_incoherentes")

    # 11. Pic : moyenne mensuelle > PIC_RATIO × historique (seulement si l'historique est connu)
    hist = f.get("historique_moyenne_mensuelle")
    if hist and f.get("moyenne_mensuelle") and f["moyenne_mensuelle"] > PIC_RATIO * hist:
        found.append("pic_consommation")

    seen = []
    for t in found:
        if t not in seen:
            seen.append(t)
    return seen
