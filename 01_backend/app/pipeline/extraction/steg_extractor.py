# File: backend/app/pipeline/extraction/steg_extractor.py
"""
Extracteur dédié aux factures réelles STEG (espace client espace.steg.com.tn).

Ces factures sont des PDF avec couche texte : on lit le texte directement
(pypdfium2), sans OCR. C'est exact et quasi instantané, alors que l'OCR d'une
page aussi dense prend plusieurs minutes sur CPU et confond les colonnes.

Le gabarit officiel n'est reconnu que si les marqueurs propres à la STEG sont
présents (« Total Consommation & Services », « MONTANT TOTAL » et les rubriques
numérotées (14) et (16)). Tout autre document suit le pipeline PP-OCR habituel.

Correspondance avec le schéma unifié :
  - lignes        : lignes de consommation et redevances fixes (avec taux de TVA),
                    plus une ligne par rubrique « Services » non nulle ;
  - subtotal (HT) : Total Consommation & Services, rubrique (14) ;
  - tax           : TOTAL TAXES, rubrique (15) = TVA (10) + contributions (6)-(9) ;
  - total (TTC)   : MONTANT TOTAL, rubrique (16).
Les contrôles standard s'appliquent donc tels quels :
  qté × P.U. = montant, Σ lignes = HT, HT + taxes = TTC.
"""
import logging
import re
from typing import Optional

from app.pipeline.extraction.lineage import (
    DocumentLineage,
    FieldExtractionResult,
    SourceEvidence,
)

logger = logging.getLogger(__name__)

ENGINE = "PDF-TextLayer"
SELLER = "STEG — Société Tunisienne de l'Electricité et du Gaz"

_NUM = r"-?\d+(?:\.\d+)?"
# tva  montant_ht  p.u.(3 décimales)  entiers...  libellé
_LINE_RE = re.compile(r"^(\d{1,2}) (\d+(?:\.\d+)?) (\d+\.\d{3})((?: \d+)*) ?(.*)$")
# ligne d'index sans montant : 0 qté nouveau ancien mois puissance compteur libellé
_INDEX_RE = re.compile(r"^0 (\d+) (\d+) (\d+) (\d+) (\d+) \d+ \S")


def _field(value, raw: str = "", confidence: float = 0.99, status: str = "FOUND_EXACT"):
    if value is None or value == "":
        return FieldExtractionResult(None, 0.0, ENGINE, "NOT_FOUND")
    ev = [SourceEvidence(page_number=1, raw_text=raw or str(value), confidence=confidence,
                         bounding_box=None, engine_name=ENGINE)]
    return FieldExtractionResult(value, confidence, ENGINE, status, ev)


def _rubrique(text: str, num: int) -> Optional[float]:
    """Montant d'une rubrique numérotée STEG, ex. « ...(14) 625.072 »."""
    m = re.search(rf"\({num}\)\s*({_NUM})(?!\S)", text)
    return float(m.group(1)) if m else None


def _a_payer(text: str) -> Optional[float]:
    """Montant à payer (19) : la valeur est imprimée sur la ligne qui précède le libellé."""
    m = re.search(rf"(?m)^({_NUM})\s*\n[^\n]*\(19\)", text) or re.search(rf"\(19\)\s*({_NUM})(?!\S)", text)
    return float(m.group(1)) if m else None


def _nombres_rubrique(text: str, num: int) -> list:
    """Tous les nombres imprimés après « (num) » sur la même ligne, ex. (6) 882 5 4.410."""
    m = re.search(rf"\({num}\)((?:[ \t]+{_NUM})+)", text)
    return [float(x) for x in m.group(1).split()] if m else []


def _taxe_detail(nums: list, total_seul: bool = False) -> dict:
    """Nombres d'une ligne de taxe : [qté, P.U., total], [P.U., total] ou une valeur seule
    (un P.U. sans consommation pour (6), (8), (9) ; le total pour (7))."""
    if len(nums) >= 3:
        return {"qte": nums[-3], "pu": nums[-2], "total": nums[-1]}
    if len(nums) == 2:
        return {"qte": None, "pu": nums[0], "total": nums[1]}
    if len(nums) == 1:
        return {"qte": None, "pu": None, "total": nums[0]} if total_seul else {"qte": None, "pu": nums[0], "total": 0.0}
    return {"qte": None, "pu": None, "total": None}


def _date_apres(lines: list, marqueur: str) -> Optional[str]:
    for i, l in enumerate(lines):
        if marqueur in l:
            for nxt in lines[i:i + 3]:
                m = re.search(r"\d{4}-\d{2}-\d{2}", nxt)
                if m:
                    return m.group(0)
    return None


def _totaux_rubriques(lines: list) -> dict:
    """(11), (12), (13) : montants imprimés seuls sur leur ligne dans chaque bloc."""
    def nombres(a, b):
        return [float(l.strip()) for l in lines[a:b] if re.fullmatch(_NUM, l.strip())]
    idx = {k: next((i for i, l in enumerate(lines) if l.strip() == k), None) for k in ("Ancien", "غاز", "خدمات")}
    fin = next((i for i, l in enumerate(lines) if "(14)" in l), len(lines))
    out = {}
    if idx["Ancien"] is not None and idx["غاز"] is not None:
        n = nombres(idx["Ancien"] + 1, idx["غاز"])
        out["total_electricite"] = n[-1] if n else None
    if idx["غاز"] is not None and idx["خدمات"] is not None:
        n = nombres(idx["غاز"] + 1, idx["خدمات"])
        out["total_gaz"] = n[-1] if n else None
    if idx["خدمات"] is not None:
        n = nombres(idx["خدمات"] + 1, fin)
        out["total_services"] = n[-1] if n else None
    return out


def read_pdf_text(path: str) -> str:
    """Texte de la première page d'un PDF, chaîne vide si absent ou illisible."""
    try:
        import pypdfium2 as pdfium
        pdf = pdfium.PdfDocument(path)
        try:
            return pdf[0].get_textpage().get_text_range() or ""
        finally:
            pdf.close()
    except Exception as e:  # PDF scanné, protégé ou corrompu → pipeline OCR
        logger.info(f"[STEG] Couche texte illisible ({e}) -> pipeline OCR")
        return ""


def is_steg_invoice(text: str) -> bool:
    return (
        "Total Consommation & Services" in text
        and "MONTANT TOTAL" in text
        and _rubrique(text, 14) is not None
        and _rubrique(text, 16) is not None
    )


def _invoice_number(text: str) -> Optional[str]:
    m = re.search(r"Facture ref\s*:\s*(\d{6,})", text)
    if m:
        return m.group(1)
    # Ligne « المرجع : 0 372 73316 : Référence » : groupes inversés par l'ordre RTL
    m = re.search(r"المرجع\s*:\s*([\d ]+?)\s*:\s*R[ée]f[ée]rence", text)
    if m:
        return "".join(reversed(m.group(1).split()))
    m = re.search(r"R[ée]f[ée]rence\s*:\s*([\d ]{6,})", text)
    return m.group(1).replace(" ", "") if m else None


def _client(lines: list) -> Optional[str]:
    for i, line in enumerate(lines):
        if "Référence" in line or "Reference" in line:
            if i + 1 < len(lines):
                name = lines[i + 1].split(",")[0].strip()
                # artefact d'extraction RTL : lettre latine collée devant l'arabe
                name = re.sub(r"^[A-Za-z](?=[؀-ۿ])", "", name).strip()
                return name or None
    return None


def _to_iso(d: Optional[str]) -> Optional[str]:
    """'05/10/2026' -> '2026-10-05'."""
    if not d:
        return None
    j, m, a = d.split("/")
    return f"{a}-{m}-{j}"


def _period(text: str):
    dates = re.findall(r"(\d{4})-(\d{2})-(\d{2})", text.split("FACTURE SUR")[-1][:200])
    if len(dates) >= 2:
        (y1, m1, d1), (y2, m2, d2) = dates[0], dates[1]
        return f"{d1}/{m1}/{y1}", f"{d2}/{m2}/{y2}"
    return None, None


def _items(lines: list, text: str) -> list:
    """Lignes de consommation / redevances, puis rubriques Services non nulles."""
    try:
        end = next(i for i, l in enumerate(lines) if "(14)" in l)
    except StopIteration:
        end = len(lines)
    try:
        start = next(i for i, l in enumerate(lines) if l.strip() == "Ancien")
    except StopIteration:
        start = 0

    items, puissance, in_fixes, section = [], None, False, "elec"
    stats = {"elec_qte": 0, "somme_lignes_elec": 0.0, "somme_lignes_gaz": 0.0,
             "bases_tva": [], "index": []}
    for line in lines[start:end]:
        s = line.strip()
        if s == "غاز":
            section, in_fixes = "gaz", False
            continue
        if s == "خدمات":
            break
        if "Redevances" in s:
            in_fixes = True
            continue
        mi = _INDEX_RE.match(s)
        if mi:
            puissance = int(mi.group(5))
            stats["index"].append({"libelle": s.split()[-1], "qte": int(mi.group(1)),
                                   "nouveau": int(mi.group(2)), "ancien": int(mi.group(3))})
            continue
        m = _LINE_RE.match(s)
        if not m:
            continue
        tva, ht, pu = int(m.group(1)), float(m.group(2)), float(m.group(3))
        ints = [int(x) for x in m.group(4).split()]
        label = m.group(5).strip().rstrip(":") or "Consommation"

        if not in_fixes:
            # consommation : qté, index nouveau, index ancien, mois, puissance, compteur
            qty = ints[0] if ints else None
            if len(ints) >= 5:
                puissance = ints[4]
            if len(ints) >= 3:
                stats["index"].append({"libelle": label, "qte": ints[0], "nouveau": ints[1], "ancien": ints[2]})
            if section == "elec" and qty is not None:
                stats["elec_qte"] += qty
            desc = f"Électricité — {label}" + (f" ({qty} kWh)" if qty is not None else "")
        else:
            # redevance fixe : montant = mois × puissance × P.U.
            mois = ints[0] if ints else None
            p = ints[1] if len(ints) >= 2 else puissance
            qty = mois * p if (mois is not None and p is not None) else mois
            if qty is not None and abs(qty * pu - ht) > 0.05 and mois and abs(mois * pu - ht) <= 0.05:
                qty = mois
            detail = f" ({mois} mois × {p} kVA)" if (mois is not None and p is not None and qty == mois * p) else ""
            desc = f"Redevances fixes — {label}{detail}"
        stats["somme_lignes_" + section] += ht
        stats["bases_tva"].append([ht, tva])
        items.append({
            "description": _field(desc, s),
            "qty": _field(qty, s),
            "unit_price": _field(pu, s),
            "amount": _field(ht, s),
            "vat_rate": _field(tva, s),
        })

    # Rubrique Services : libellés du bloc d'en-tête, montant = dernier nombre du bloc « خدمات »
    services_total = None
    try:
        k = next(i for i, l in enumerate(lines) if l.strip() == "خدمات")
        nums = [float(l.strip()) for l in lines[k + 1:end] if re.fullmatch(_NUM, l.strip())]
        services_total = nums[-1] if nums else None
    except StopIteration:
        pass
    if services_total:
        labels = []
        try:
            k = next(i for i, l in enumerate(lines) if l.strip() == "Services")
            for l in lines[k + 1:k + 6]:
                if "(13)" in l:
                    break
                labels.append(l.strip())
        except StopIteration:
            pass
        desc = "Services — " + (", ".join(labels) if labels else "échéances")
        items.append({
            "description": _field(desc),
            "qty": _field(1),
            "unit_price": _field(services_total),
            "amount": _field(services_total),
        })
    return items, stats


def extract_steg(text: str) -> tuple[DocumentLineage, dict]:
    """Construit le DocumentLineage d'une facture STEG à partir de sa couche texte."""
    lines = [l for l in text.splitlines() if l.strip()]
    subtotal = _rubrique(text, 14)
    total = _rubrique(text, 16)
    taxes = _rubrique(text, 15)
    tva = _rubrique(text, 10)
    period_start, period_end = _period(text)

    lineage = DocumentLineage(
        invoice_number=_field(_invoice_number(text)),
        seller=_field(SELLER),
        invoice_date=_field(period_end),
        subtotal=_field(subtotal),
        tax=_field(taxes),
        total=_field(total),
        client=_field(_client(lines)),
        items=[],
    )
    items, stats = _items(lines, text)
    lineage.items = items
    t6, t7, t8, t9 = (_nombres_rubrique(text, n) for n in (6, 7, 8, 9))
    details = {
        "gabarit": "STEG (couche texte PDF)",
        "periode": f"{period_start} → {period_end}" if period_start else None,
        "periode_du": _to_iso(period_start), "periode_au": _to_iso(period_end),
        "date_limite": _date_apres(lines, "الرجاء الدفع قبل"),
        **_totaux_rubriques(lines),
        "total_conso_services": subtotal,
        # Taxes : la dernière valeur de la ligne est le total quand qté/P.U. la précèdent ;
        # une valeur seule en (6), (8), (9) est un P.U. sans consommation (total nul).
        "contribution_cl": t6[-1] if len(t6) >= 2 else 0.0,
        "contribution_rtt": t7[-1] if t7 else 0.0,
        "fte_electricite": t8[-1] if len(t8) >= 2 else 0.0,
        "fte_gaz": t9[-1] if len(t9) >= 2 else 0.0,
        "tva_seule": tva,
        "contributions": round(taxes - tva, 3) if (taxes is not None and tva is not None) else None,
        "total_taxes": taxes,
        "montant_total": total,
        "arrieres": _rubrique(text, 17),
        "paiements_precedents": _rubrique(text, 18),
        "montant_a_payer": _a_payer(text),
        **stats,
        # Qté et P.U. imprimés des rubriques (6)–(9) : base des contrôles de taxes (aucun taux fixe)
        "taxes_detail": {k: _taxe_detail(t, total_seul=(k == "contribution_rtt")) for k, t in (
            ("contribution_cl", t6), ("contribution_rtt", t7), ("fte_electricite", t8), ("fte_gaz", t9))},
    }
    logger.info(
        f"[STEG] n°={lineage.invoice_number.value} HT={subtotal} taxes={taxes} "
        f"(TVA={tva}) TTC={total} lignes={len(lineage.items)}"
    )
    return lineage, details
