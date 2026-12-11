# File: backend/app/pipeline/extraction/steg_layout.py
"""
Analyse positionnelle de la facture STEG → `donnees_steg` (tous les champs de la facture).

Un même analyseur sert deux sources :
  - PDF de l'espace client : caractères + positions de la couche texte (pypdfium2), sans OCR ;
  - images (photo, scan, PNG) : blocs + polygones renvoyés par PaddleOCR.

Les deux sont ramenés à des mots {text, x0, x1, y0, y1}, regroupés en lignes visuelles.
Les colonnes du tableau « Consommation & Services » sont repérées par leurs en-têtes ;
chaque nombre va dans la colonne la plus proche. « Puissance / Débit » et « P.U. (3) »
restent donc deux champs distincts.

La structure produite (empty_steg) est celle du formulaire /split-screen.
"""
import json
import logging
import math
import re
from datetime import date
from pathlib import Path
from statistics import median
from typing import Optional

from app.pipeline.extraction.lineage import DocumentLineage, FieldExtractionResult, SourceEvidence
from app.pipeline.validation.steg_rules import facture_sur_releve

logger = logging.getLogger(__name__)

SELLER = "STEG — Société Tunisienne de l'Electricité et du Gaz"
AUTORISATION_CCP = "Autorisation n° 62 du 22/08/1985"
_NUM_RE = re.compile(r"^[+-]?\d+(?:[.,]\d+)?$")
_DATE_RE = re.compile(r"(\d{4})\s*-\s*(\d{2})\s*-\s*(\d{2})")
_CONFIG_PATH = Path(__file__).resolve().parents[2] / "config" / "steg_pv.json"


def pv_config() -> dict:
    """Libellés photovoltaïques configurables (app/config/steg_pv.json)."""
    try:
        return json.loads(_CONFIG_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"injection": ["PROSOL"], "soutirage": ["ECLAIRAGE"], "net": ["SOLDE"], "report": ["REPORT"],
                "rachat": ["RACHAT"]}


# ═══════════════════════════════════════════════════════════════════════
# Schéma canonique
# ═══════════════════════════════════════════════════════════════════════
def empty_line() -> dict:
    return {"libelle": None, "compteur": None, "puissance": None, "nb_mois": None, "index_ancien": None,
            "index_nouveau": None, "quantite": None, "moyenne_mensuelle": None, "pu": None,
            "montant_ht": None, "tva": None}


def empty_steg() -> dict:
    taxe = lambda: {"qte": None, "pu": None, "total": None}  # noqa: E731
    return {
        "entete": {"fournisseur": "STEG", "district": None, "reference": None, "client_nom": None,
                   "client_adresse": None, "code_barres": None, "n_depannage": None,
                   "type_facture": None, "periode_du": None, "periode_au": None, "date_emission": None},
        "electricite": {"lignes": [], "redevances": [], "total": None},
        "photovoltaique": {"actif": False, "puissance_kwc": None, "compteur": None,
                           "soutirage": {"ancien": None, "nouveau": None, "quantite": None},
                           "injection": {"ancien": None, "nouveau": None, "quantite": None},
                           "report_precedent": None, "energie_nette": None, "excedent_reporte": None,
                           "rachat": {"quantite": None, "pu": None, "montant": None}},
        "gaz": {"lignes": [], "redevances": [], "total": None},
        "services": {"lignes": [], "total": None},
        "total_conso_services": None,
        "taxes": {"contribution_cl": taxe(), "contribution_rtt": taxe(), "fte_electricite": taxe(),
                  "fte_gaz": taxe(), "tva": taxe(), "total": None, "fte_prorata": False},
        "montants": {"montant_total": None, "arrieres": None, "paiements_precedents": None,
                     "montant_a_payer": None, "montant_lettres": None, "date_limite": None,
                     "date_prochaine_releve": None},
        "ccp": {"code": None, "montant": None, "reference": None, "cle": None, "autorisation": AUTORISATION_CCP},
        "source": None,
    }


# ═══════════════════════════════════════════════════════════════════════
# Sources → mots positionnés
# ═══════════════════════════════════════════════════════════════════════
def read_pdf_words(path: str) -> list:
    """Mots positionnés depuis la couche texte : segments de texte pdfium fusionnés par ligne.

    Les PDF STEG découpent ou dupliquent certains segments (effet gras) : les segments qui se
    chevauchent sur une même ligne sont fusionnés en une zone, dont le texte est relu d'un bloc.
    """
    import pypdfium2 as pdfium
    pdf = pdfium.PdfDocument(path)
    try:
        page = pdf[0]
        _, height = page.get_size()
        tp = page.get_textpage()
        rects = []
        for i in range(tp.count_rects()):
            l, b, r, t = tp.get_rect(i)
            if r > l and t > b:
                rects.append({"l": l, "b": b, "r": r, "t": t, "yc": height - (t + b) / 2})
        h = median([x["t"] - x["b"] for x in rects] or [8]) or 8
        rows = []
        for line in _cluster(rects, h * 0.35):
            line.sort(key=lambda x: x["l"])
            runs = []
            for x in line:
                if runs and x["l"] <= runs[-1]["r"] + 0.3:
                    run = runs[-1]
                    run["r"], run["b"], run["t"] = max(run["r"], x["r"]), min(run["b"], x["b"]), max(run["t"], x["t"])
                else:
                    runs.append(dict(x))
            for run in runs:
                text = tp.get_text_bounded(run["l"], run["b"], run["r"], run["t"]) or ""
                text = re.sub(r"\s+", " ", text.replace("\ufffe", "")).strip()
                if text:
                    rows.append({"text": text, "bbox": [[run["l"], height - run["t"]], [run["r"], height - run["b"]]]})
    finally:
        pdf.close()
    return ocr_rows_to_words(rows)


def ocr_rows_to_words(rows: list) -> list:
    """Blocs PaddleOCR (texte + polygone) → mots positionnés (largeur répartie au prorata)."""
    words = []
    for r in rows:
        text = str(r.get("text") or "").strip()
        box = r.get("bbox")
        if not text or box is None:
            continue
        try:
            pts = box.tolist() if hasattr(box, "tolist") else box
            xs, ys = [float(p[0]) for p in pts], [float(p[1]) for p in pts]
        except (TypeError, ValueError, IndexError):
            continue
        x0, x1, y0, y1 = min(xs), max(xs), min(ys), max(ys)
        n, pos = max(len(text), 1), 0
        for part in text.split():
            start = text.index(part, pos)
            pos = start + len(part)
            words.append({"text": part, "x0": x0 + (x1 - x0) * start / n, "x1": x0 + (x1 - x0) * pos / n,
                          "y0": y0, "y1": y1})
    return words


def looks_like_steg(words: list) -> bool:
    t = " ".join(w["text"] for w in words)
    return bool(re.search(r"Consommation\s*&?\s*Services", t, re.I)) and bool(re.search(r"MONTANT\s+TOTAL", t, re.I))


# ═══════════════════════════════════════════════════════════════════════
# Mise en page
# ═══════════════════════════════════════════════════════════════════════
def _cluster(items: list, tol: float) -> list:
    lines, cur, ref = [], [], None
    for w in sorted(items, key=lambda w: w["yc"]):
        if cur and abs(w["yc"] - ref) > tol:
            lines.append(cur)
            cur = []
        if not cur:
            ref = w["yc"]
        cur.append(w)
    if cur:
        lines.append(cur)
    return lines


def _num(s) -> Optional[float]:
    if s is None:
        return None
    t = str(s).strip().replace(" ", "").lstrip("+")
    if not _NUM_RE.match(t):
        return None
    try:
        return float(t.replace(",", "."))
    except ValueError:
        return None


def _clean(v):
    return int(v) if isinstance(v, float) and v.is_integer() else v


class Layout:
    def __init__(self, words: list):
        self.words = [dict(w, xc=(w["x0"] + w["x1"]) / 2, yc=(w["y0"] + w["y1"]) / 2) for w in words]
        self.h = median([w["y1"] - w["y0"] for w in self.words] or [10]) or 10
        self.W = max((w["x1"] for w in self.words), default=1)
        self.lines = [sorted(l, key=lambda w: w["x0"]) for l in _cluster(self.words, self.h * 0.5)]

    @staticmethod
    def text(ws) -> str:
        return " ".join(w["text"] for w in ws)

    def _zone(self, ws, x_min, x_max):
        return [w for w in ws if (x_min is None or w["xc"] >= x_min) and (x_max is None or w["xc"] <= x_max)]

    def find(self, pattern, y_min=None, y_max=None, x_min=None, x_max=None):
        """Première ligne visuelle (de haut en bas) dont le texte correspond, dans une zone."""
        rx = re.compile(pattern, re.I)
        for line in self.lines:
            sub = self._zone(line, x_min, x_max)
            if not sub:
                continue
            yc = sub[0]["yc"]
            if (y_min is not None and yc <= y_min) or (y_max is not None and yc >= y_max):
                continue
            if rx.search(self.text(sub)):
                return sub
        return None

    def word(self, pattern, y_min=None, y_max=None, x_min=None, x_max=None):
        """Premier MOT (de haut en bas) qui correspond au motif, dans une zone."""
        rx = re.compile(pattern, re.I)
        for line in self.lines:
            for w in self._zone(line, x_min, x_max):
                if (y_min is not None and w["yc"] <= y_min) or (y_max is not None and w["yc"] >= y_max):
                    continue
                if rx.search(w["text"]):
                    return w
        return None

    def numbers(self, y_min, y_max, x_min=None, x_max=None):
        return [w for w in self.words if y_min <= w["yc"] <= y_max and _num(w["text"]) is not None
                and (x_min is None or w["xc"] >= x_min) and (x_max is None or w["xc"] <= x_max)]

    def number_left_of(self, label, dy=1.3, x_max=None):
        """Montant imprimé à gauche d'un libellé (rubriques (11) à (19))."""
        if not label:
            return None
        lim = label["x0"] + 2 if x_max is None else x_max
        cands = [w for w in self.words if w["x1"] <= lim and _num(w["text"]) is not None
                 and abs(w["yc"] - label["yc"]) <= self.h * dy]
        if not cands:
            return None
        best = min(cands, key=lambda w: (abs(w["yc"] - label["yc"]) > self.h * 0.7, w["x0"]))
        return _num(best["text"])


# ═══════════════════════════════════════════════════════════════════════
# Tableau Consommation & Services
# ═══════════════════════════════════════════════════════════════════════
_COLS = [
    ("tva", r"^T?VA\(?%?\)?$|^TVA"), ("montant_ht", r"^Montant"), ("pu", r"^P\.U\.?|^PU$"),
    ("moyenne_mensuelle", r"^Moyenne$|^Mensuelle$"), ("quantite", r"^Quantit"), ("index_nouveau", r"^Nouveau$"),
    ("index_ancien", r"^Ancien$"), ("nb_mois", r"^Nbr|^Mois$"), ("puissance", r"^Puissance|^D[ée]bit$"),
    ("libelle", r"^Libell"),
]


def _table_columns(L: Layout, y_max):
    q = L.word(r"^Quantit", y_max=y_max)
    if not q:
        return None, None
    band = [w for w in L.words if abs(w["yc"] - q["yc"]) <= L.h * 3.2]
    cols = {}
    for key, pat in _COLS:
        ws = [w for w in band if re.search(pat, w["text"], re.I)]
        if key in ("tva", "montant_ht"):
            ws = [w for w in ws if w["xc"] < L.W * 0.3]
        if ws:
            cols[key] = sum(w["xc"] for w in ws) / len(ws)
    return cols, max(w["y1"] for w in band)


def _parse_row(line, cols, L) -> Optional[dict]:
    lib_x = cols.get("libelle", L.W * 0.85)
    lib_min = (cols.get("puissance", lib_x - L.W * 0.12) + lib_x) / 2
    nums = [w for w in line if w["xc"] < lib_min and _num(w["text"]) is not None]
    label_words = [w for w in line if w["xc"] >= lib_min]
    if not nums and not label_words:
        return None
    row = empty_line()
    num_cols = {k: x for k, x in cols.items() if k != "libelle"}
    taken = {}
    for w in nums:
        k = min(num_cols, key=lambda c: abs(num_cols[c] - w["xc"]))
        if k not in taken or abs(num_cols[k] - w["xc"]) < abs(num_cols[k] - taken[k]["xc"]):
            taken[k] = w
    for k, w in taken.items():
        row[k] = _clean(_num(w["text"]))
    label = " ".join(w["text"] for w in label_words if re.search(r"[A-Za-zÀ-ÿ0-9]", w["text"]))
    m = re.match(r"^(\d{5,})\s*(.*)$", label)
    if m:
        row["compteur"], label = m.group(1), m.group(2)
    row["libelle"] = label.rstrip(":").strip() or None
    if not nums and not row["compteur"]:
        return None
    return row


def _section_rows(L, cols, y_start, y_end):
    lignes, redevances, in_fixes = [], [], False
    for line in L.lines:
        yc = line[0]["yc"]
        if yc <= y_start or yc >= y_end:
            continue
        txt = L.text(line)
        if re.search(r"Redevances|Fixes", txt, re.I):
            in_fixes = True
            nums = [w for w in line if _num(w["text"]) is not None and not re.match(r"^\(\d+\)$", w["text"])]
            if not nums:
                continue
        if re.search(r"^(Electricit|Gaz)\w*$", txt.strip(), re.I):
            continue
        row = _parse_row(line, cols, L)
        if row:
            (redevances if in_fixes else lignes).append(row)
    # Une ligne sans montant ni libellé lisible, avec un compteur seul : on la fusionne à la suivante
    return lignes, redevances


def _services(L, y_start, y_end) -> list:
    head = L.word(r"Ech[ée]ances|^Mt$", y_min=y_start - L.h, y_max=y_end)
    if not head:
        return []
    band = [w for w in L.words if abs(w["yc"] - head["yc"]) <= L.h * 1.5]
    pats = (("tva", r"^T?VA"), ("mt_echeance", r"^Mt$"), ("echeances_restantes", r"^Ech[ée]ances$"),
            ("solde_restant", r"^Solde$"), ("solde_precedent", r"^Solde$"))
    cols = {}
    soldes = sorted([w for w in band if re.search(r"^Solde$", w["text"], re.I)], key=lambda w: w["xc"])
    for key, pat in pats:
        if key.startswith("solde"):
            continue
        ws = [w for w in band if re.search(pat, w["text"], re.I)]
        if key == "echeances_restantes":
            ws = [w for w in ws if not any(abs(w["x0"] - m["x1"]) < L.h * 1.2 for m in band if m["text"] == "Mt")]
        if ws:
            cols[key] = ws[0]["xc"] + (L.h * 1.5 if key == "mt_echeance" else 0)
    if soldes:
        cols["solde_restant"] = soldes[0]["xc"] + L.h * 2
        if len(soldes) > 1:
            cols["solde_precedent"] = soldes[-1]["xc"] + L.h * 2
    label_min = (max(cols.values()) + L.h * 6) if cols else L.W * 0.7
    out = []
    for line in L.lines:
        yc = line[0]["yc"]
        if yc <= head["yc"] + L.h * 0.9 or yc >= y_end:
            continue
        nums = [w for w in line if w["xc"] < label_min and _num(w["text"]) is not None]
        label = " ".join(w["text"] for w in line if w["xc"] >= label_min and re.search(r"[A-Za-z0-9]", w["text"]))
        if not nums and not label:
            continue
        row = {"libelle": label or None, "solde_precedent": None, "solde_restant": None,
               "echeances_restantes": None, "mt_echeance": None, "tva": None}
        for w in nums:
            k = min(cols, key=lambda c: abs(cols[c] - w["xc"])) if cols else "mt_echeance"
            row[k] = _clean(_num(w["text"]))
        out.append(row)
    return out


def _taxes(L, y_start, y_end, x_label_min) -> dict:
    t = empty_steg()["taxes"]
    heads = {k: L.word(p, y_min=y_start, y_max=y_start + L.h * 4, x_min=L.W * 0.35, x_max=x_label_min)
             for k, p in (("total", r"^Total"), ("pu", r"^P\.U|^PU\b"), ("qte", r"^Qt"))}
    cols = {k: w["xc"] for k, w in heads.items() if w}
    if not cols:
        return t
    x_left = min(cols.values()) - L.h * 5
    rubriques = [("contribution_cl", r"\(6\)|Contribu\w*\s*C?L\b"), ("contribution_rtt", r"\(7\)|RTT"),
                 ("fte_electricite", r"\(8\)|FTE\s*\(?E"), ("fte_gaz", r"\(9\)|T?E\s*\(G"),
                 ("tva", r"\(10\)|^TVA")]
    for key, pat in rubriques:
        lbl = L.find(pat, y_min=y_start, y_max=y_end, x_min=x_label_min)
        if not lbl:
            continue
        yc = lbl[0]["yc"]
        for w in L.numbers(yc - L.h * 0.9, yc + L.h * 0.9, x_min=x_left, x_max=x_label_min):
            k = min(cols, key=lambda c: abs(cols[c] - w["xc"]))
            t[key][k] = _clean(_num(w["text"]))
    return t


# ═══════════════════════════════════════════════════════════════════════
# Analyse complète
# ═══════════════════════════════════════════════════════════════════════
def parse_steg(words: list, source: str) -> dict:
    L = Layout(words)
    d = empty_steg()
    d["source"] = source
    e = d["entete"]
    conso = L.word(r"^CONSOMMAT")
    y_conso = conso["yc"] if conso else L.h * 40

    # ── En-tête ──────────────────────────────────────────────────────
    ref = L.find(r"R[ée]f[ée]rence", y_max=y_conso)
    if ref:
        lab = next(w for w in ref if re.search(r"R[ée]f[ée]rence", w["text"], re.I))
        digits = [w["text"] for w in ref if w["x0"] > lab["x0"] - 1 and re.fullmatch(r"\d+", w["text"])
                  and abs(w["xc"] - lab["xc"]) < L.W * 0.3]
        e["reference"] = " ".join(digits) or None
        e["_ref_groups"] = digits
    dep = L.find(r"pannage", y_max=y_conso)
    if dep:
        ds = [w["text"] for w in dep if re.fullmatch(r"\d{6,}", w["text"])]
        e["n_depannage"] = ds[0] if ds else None
    dis = L.find(r"District", y_max=y_conso)
    if dis:
        lab = next(w for w in dis if "istrict" in w["text"])
        vals = [w["text"] for w in dis if w["x0"] > lab["x1"] and re.fullmatch(r"[A-Z][A-Z'\-]+", w["text"])]
        e["district"] = " ".join(vals) or None
    ty = L.find(r"FACTURE\s+[A-Z]{3}", y_max=y_conso)
    if ty:
        m = re.search(r"FACTURE(\s+[A-Z]{2,})+", L.text(ty))
        e["type_facture"] = m.group(0).strip() if m else None
    dates_hdr = []
    for line in L.lines:
        if (ref[0]["yc"] if ref else 0) - L.h < line[0]["yc"] < y_conso:
            joined = "".join(w["text"] for w in line)
            dates_hdr += ["-".join(m) for m in re.findall(r"(20\d{2})\D?([01]\d)\D?([0-3]\d)", joined)]
    if len(dates_hdr) >= 2:
        e["periode_du"], e["periode_au"] = sorted(dates_hdr[:2])
    if ref:
        client = []
        for line in L.lines:
            if ref[0]["yc"] + L.h * 0.5 < line[0]["yc"] < y_conso:
                left = [w for w in line if w["xc"] < L.W * 0.5]
                txt = L.text(left)
                if len(re.findall(r"[A-Za-z]", txt)) >= 4 and not re.search(r"District|pannage|FACTURE", txt):
                    client.append(txt)
        if client:
            first = client[0]
            e["client_nom"] = first.split(",")[0].strip()
            rest = [first.split(",", 1)[1].strip()] if "," in first else []
            e["client_adresse"] = ", ".join(rest + client[1:]) or None

    # ── Tableau Consommation & Services ──────────────────────────────
    lab_conso = L.find(r"Total\s+Consommation|Consommation\s*&\s*Services$", y_min=y_conso + L.h)
    y_tconso = lab_conso[0]["yc"] if lab_conso else L.h * 1e4
    cols, head_bottom = _table_columns(L, y_tconso)
    lab_elec = L.find(r"Total\s+Electricit|Electricit\w*\s+Total", y_min=head_bottom or y_conso, y_max=y_tconso)
    lab_gaz = L.find(r"Total\s+Gaz|Gaz\s+Total", y_min=head_bottom or y_conso, y_max=y_tconso)
    lab_serv = L.find(r"Total\s+Services|Services\s+Total", y_min=head_bottom or y_conso, y_max=y_tconso)
    first = lambda l: next((w for w in l if re.search(r"Total|Electricit|Gaz|Services|Consommation", w["text"], re.I)), l[0])  # noqa: E731
    if cols and lab_elec:
        d["electricite"]["lignes"], d["electricite"]["redevances"] = _section_rows(
            L, cols, head_bottom, lab_elec[0]["yc"] - L.h * 0.6)
        d["electricite"]["total"] = L.number_left_of(first(lab_elec))
    if cols and lab_gaz:
        d["gaz"]["lignes"], d["gaz"]["redevances"] = _section_rows(
            L, cols, (lab_elec[0]["yc"] if lab_elec else head_bottom) + L.h * 0.6, lab_gaz[0]["yc"] - L.h * 0.6)
        d["gaz"]["total"] = L.number_left_of(first(lab_gaz))
    if lab_serv:
        d["services"]["lignes"] = _services(L, (lab_gaz or lab_elec or [{"yc": y_conso}])[0]["yc"] + L.h * 0.6,
                                            lab_serv[0]["yc"] - L.h * 0.6)
        d["services"]["total"] = L.number_left_of(first(lab_serv))
    if lab_conso:
        d["total_conso_services"] = L.number_left_of(first(lab_conso))

    # ── Montants (16)–(19) ───────────────────────────────────────────
    y0 = y_tconso
    m_ = d["montants"]
    mt = L.word(r"^MONTANT$", y_min=y0)
    taxes_head = L.word(r"^Taxes", y_min=y0 - L.h)
    x_mid = taxes_head["x0"] - L.W * 0.25 if taxes_head else L.W * 0.45
    x_mid = min(x_mid, L.W * 0.45)
    m_["montant_total"] = L.number_left_of(mt, x_max=x_mid) if mt else None
    m_["arrieres"] = L.number_left_of(L.word(r"^Arri[ée]r", y_min=y0), x_max=x_mid)
    m_["paiements_precedents"] = L.number_left_of(L.word(r"^Paiements", y_min=y0), x_max=x_mid)
    lab19 = L.word(r"^\(*19\)+$", y_min=y0, x_max=L.W * 0.5) or L.word(r"^payer$", y_min=y0)
    m_["montant_a_payer"] = L.number_left_of(lab19, dy=1.8, x_max=lab19["x0"] if lab19 else None) if lab19 else None
    lettres = L.find(r"MIL+IMES|ML+IMES|DINARS?", y_min=y0)
    if lettres:
        yl = lettres[0]["yc"]
        zone = [w for line in L.lines for w in line if yl - L.h * 2.2 < w["yc"] < yl + L.h * 2.2
                and w["xc"] < L.W * 0.65 and re.fullmatch(r"[A-ZÉÈ][A-ZÉÈ,\-]*", w["text"])]
        m_["montant_lettres"] = " ".join(w["text"] for w in zone if w["text"] not in ("MONTANT", "TOTAL")) or None

    # ── Taxes (6)–(15) ───────────────────────────────────────────────
    tt_line = L.find(r"TOTAL\s+TAXES|\(15\)", y_min=y0, x_min=L.W * 0.4)
    tt = tt_line[0] if tt_line else None
    if taxes_head:
        x_label = min((w["x0"] for w in L.words if taxes_head["yc"] < w["yc"] < (tt["yc"] if tt else 1e9)
                       and w["xc"] > L.W * 0.5 and re.search(r"Contribu|FTE|^TE$|^TVA|^TOTAL$", w["text"])),
                      default=L.W * 0.62) - 2
        d["taxes"] = _taxes(L, taxes_head["yc"] - L.h * 1.5, (tt["yc"] if tt else taxes_head["yc"] + L.h * 12) - L.h * 0.5, x_label)
        if tt:
            nums = L.numbers(tt["yc"] - L.h * 0.9, tt["yc"] + L.h * 0.9, x_min=x_mid, x_max=x_label)
            d["taxes"]["total"] = _num(max(nums, key=lambda w: w["xc"])["text"]) if nums else None

    # ── Dates (limite de paiement, prochaine relève) ─────────────────
    ccp_lbl = L.find(r"\bCode\b.*\bMontant\b|\bCl[ée]$", y_min=y0)
    y_ccp = ccp_lbl[0]["yc"] if ccp_lbl else 1e9
    y_dates = lab19["yc"] - L.h * 2.5 if lab19 else (tt["yc"] if tt else y0)
    ds = []
    for w in L.words:
        if y_dates < w["yc"] < y_ccp - L.h * 4:
            mm = _DATE_RE.search(w["text"])
            if mm:
                ds.append((w["xc"], "-".join(mm.groups())))
    ds.sort()
    if ds:
        m_["date_limite"] = ds[0][1]
    if len(ds) > 1:
        m_["date_prochaine_releve"] = ds[1][1]

    # ── Bulletin CCP ─────────────────────────────────────────────────
    if ccp_lbl:
        labels = {}
        for k, p in (("code", r"^Code$"), ("montant", r"^Montant$"), ("reference", r"^R[ée]f[ée]rence$"), ("cle", r"^Cl[ée]$")):
            w = next((w for w in ccp_lbl if re.search(p, w["text"], re.I)), None)
            if w:
                labels[k] = w
        vals = [w for w in L.words if ccp_lbl[0]["yc"] - L.h * 3.2 < w["yc"] < ccp_lbl[0]["yc"] - L.h * 0.6
                and re.fullmatch(r"[0-9A-Z.]+", w["text"])]
        groups = {}
        for w in sorted(vals, key=lambda w: w["x0"]):
            if labels:
                k = min(labels, key=lambda c: abs(labels[c]["xc"] - w["xc"]))
                groups.setdefault(k, []).append(w["text"])
        c = d["ccp"]
        c["code"] = "".join(groups.get("code", [])) or None
        c["montant"] = _num("".join(groups.get("montant", [])))
        c["reference"] = "".join(groups.get("reference", [])) or None
        c["cle"] = "".join(groups.get("cle", [])) or None

    groups = e.pop("_ref_groups", None)
    if groups and len(groups) > 1:
        ccp = re.sub(r"\D", "", d["ccp"].get("reference") or "")
        rev = "".join(reversed(groups))
        if (ccp and rev in ccp and "".join(groups) not in ccp) or (not ccp and source.startswith("pdf")):
            e["reference"] = " ".join(reversed(groups))

    # Mention « التناسب » / « الفصل 51 لقانون المالية 2024 » : FTE calculé au prorata des tarifs
    texte = " ".join(w["text"] for w in L.words)
    d["taxes"]["fte_prorata"] = "التناسب" in texte or bool(re.search(r"الفصل\s*51", texte))

    derive_pv(d)
    return d


def derive_pv(d: dict) -> None:
    """Autoproduction (PROSOL Elec) : repère injection / soutirage / net / report par libellé."""
    cfg = pv_config()
    lignes = d["electricite"]["lignes"]

    def find(keys, with_index=None):
        for l in lignes:
            lib = (l.get("libelle") or "").upper()
            if any(k.upper() in lib for k in keys) and (with_index is None or (l.get("index_nouveau") is not None) == with_index):
                return l
        return None

    inj = find(cfg.get("injection", []), with_index=True)
    if not inj:
        return
    pv = d["photovoltaique"]
    pv["actif"] = True
    pv["compteur"] = inj.get("compteur")
    pv["injection"] = {"ancien": inj.get("index_ancien"), "nouveau": inj.get("index_nouveau"), "quantite": inj.get("quantite")}
    sout = next((l for l in lignes if l is not inj and l.get("index_nouveau") is not None
                 and l.get("index_ancien") is not None), None)
    if sout:
        pv["soutirage"] = {"ancien": sout.get("index_ancien"), "nouveau": sout.get("index_nouveau"), "quantite": sout.get("quantite")}
    rep = find(cfg.get("report", []))
    pv["report_precedent"] = next((rep[k] for k in ("quantite", "index_nouveau") if rep.get(k) is not None), 0) if rep else 0
    net = find(cfg.get("net", []), with_index=False)
    pv["energie_nette"] = net.get("quantite") if net else None
    s, i, r = (pv["soutirage"]["quantite"], pv["injection"]["quantite"], pv["report_precedent"] or 0)
    if s is not None and i is not None:
        brut = s - i - r
        pv["excedent_reporte"] = abs(brut) if brut < 0 else 0


# ═══════════════════════════════════════════════════════════════════════
# Contrôles champ par champ (mêmes règles que le formulaire /split-screen)
# ═══════════════════════════════════════════════════════════════════════
TOL = 0.01


def _f(v):
    try:
        return None if v in (None, "") else float(v)
    except (TypeError, ValueError):
        return None


def _iso(s):
    try:
        return date.fromisoformat(str(s)[:10])
    except (TypeError, ValueError):
        return None


def form_controls(d: dict) -> list:
    """Liste {champ, libelle, regle, attendu, lu, ok}. `champ` = chemin du champ dans donnees_steg."""
    out = []

    def chk(champ, libelle, regle, attendu, lu, tol=TOL):
        a, b = _f(attendu), _f(lu)
        if a is None or b is None:
            return
        out.append({"champ": champ, "libelle": libelle, "regle": regle, "attendu": round(a, 3), "lu": round(b, 3),
                    "ok": abs(a - b) <= tol + 1e-9})

    def section_sum(sec):
        rows = lignes_montant(d[sec]["lignes"]) + d[sec]["redevances"]
        vals = [_f(r.get("montant_ht")) for r in rows if _f(r.get("montant_ht")) is not None]
        return sum(vals) if vals else None

    for sec in ("electricite", "gaz"):
        for kind in ("lignes", "redevances"):
            for i, r in enumerate(d[sec][kind]):
                p = f"{sec}.{kind}.{i}"
                lib = f"{r.get('compteur') or ''} {r.get('libelle') or ''}".strip()
                a, n, q = _f(r.get("index_ancien")), _f(r.get("index_nouveau")), _f(r.get("quantite"))
                q_compteur = tranche_total(d[sec][kind], i) if kind == "lignes" else q
                if kind == "lignes" and q is not None and not _billed(r):
                    tr = next((t for g, t in compteur_groupes(d[sec][kind]) if g == i), [])
                    tq = [_f(d[sec][kind][j].get("quantite")) for j in tr if _f(d[sec][kind][j].get("quantite")) is not None]
                    if tq:
                        chk(f"{p}.quantite", f"Tranches {lib}", "Σ quantités des tranches = quantité du compteur", sum(tq), q, tol=0)
                if a is not None and n is not None and facture_sur_releve(d["entete"].get("type_facture")):
                    if n < a:
                        out.append({"champ": f"{p}.index_nouveau", "libelle": f"Index {lib}", "regle": "nouveau ≥ ancien",
                                    "attendu": a, "lu": n, "ok": False})
                    else:
                        chk(f"{p}.quantite", f"Quantité {lib}", "nouveau − ancien = Σ quantités des tranches",
                            n - a, q_compteur, tol=0)
                mois = _f(r.get("nb_mois"))
                if q_compteur is not None and mois:
                    chk(f"{p}.moyenne_mensuelle", f"Moyenne {lib}", "moyenne = qté / mois", q_compteur / mois,
                        r.get("moyenne_mensuelle"), tol=1)
                pu = _f(r.get("pu"))
                qf = q if kind == "lignes" else _f(redevance_quantite(d, sec, r))
                if qf is not None and pu is not None:
                    chk(f"{p}.montant_ht", f"Montant HT {lib}",
                        "HT = qté × P.U." if kind == "lignes" else "HT = Puissance / Débit × Nbre de mois × P.U.",
                        qf * pu, r.get("montant_ht"))
        chk(f"{sec}.total", "Total Électricité (11)" if sec == "electricite" else "Total Gaz (12)",
            "Σ montants HT de la section", section_sum(sec), d[sec]["total"])

    sv = [_f(s.get("mt_echeance")) for s in d["services"]["lignes"] if _f(s.get("mt_echeance")) is not None]
    chk("services.total", "Total Services (13)", "Σ montants des échéances", sum(sv) if sv else None, d["services"]["total"])
    for i, s in enumerate(d["services"]["lignes"]):
        n, mt, rest = _f(s.get("echeances_restantes")), _f(s.get("mt_echeance")), _f(s.get("solde_restant"))
        if n is not None and mt is not None and rest is not None:
            chk(f"services.lignes.{i}.solde_restant", f"Solde restant {s.get('libelle') or ''}",
                "solde restant dû = échéances restantes × montant échéance", n * mt, rest, tol=max(TOL, mt))
    t11, t12, t13 = _f(d["electricite"]["total"]), _f(d["gaz"]["total"]), _f(d["services"]["total"])
    chk("total_conso_services", "Total Consommation & Services (14)", "(11) + (12) + (13)",
        None if t11 is None and t12 is None and t13 is None else (t11 or 0) + (t12 or 0) + (t13 or 0),
        d["total_conso_services"])

    tx = d["taxes"]
    for k, lib in (("contribution_cl", "CL (6)"), ("contribution_rtt", "RTT (7)"), ("fte_electricite", "FTE Élec (8)"),
                   ("fte_gaz", "FTE Gaz (9)")):
        q, pu = _f(tx[k].get("qte")), _f(tx[k].get("pu"))
        if k.startswith("fte") and tx.get("fte_prorata"):
            continue   # FTE au prorata : non vérifiable
        if q is not None and pu is not None:
            chk(f"taxes.{k}.total", lib, "Total = Qté × P.U. imprimé (millimes ÷ 1000)", q * pu / 1000, tx[k].get("total"))
    parts = [_f(tx[k].get("total")) for k in ("contribution_cl", "contribution_rtt", "fte_electricite", "fte_gaz", "tva")]
    chk("taxes.total", "TOTAL TAXES (15)", "(6) + (7) + (8) + (9) + (10)",
        sum(p or 0 for p in parts) if any(p is not None for p in parts) else None, tx["total"])

    m = d["montants"]
    t14, t15 = _f(d["total_conso_services"]), _f(tx["total"])
    chk("montants.montant_total", "MONTANT TOTAL (16)", "(14) + (15)",
        None if t14 is None or t15 is None else t14 + t15, m["montant_total"])
    t16 = _f(m["montant_total"])
    if t16 is not None:
        du = t16 + (_f(m["arrieres"]) or 0) + (_f(m["paiements_precedents"]) or 0)
        chk("montants.montant_a_payer", "Montant à payer (19)", "partie entière de (16) + (17) + (18)",
            max(0, math.floor(du + 1e-9)), m["montant_a_payer"])
    chk("ccp.montant", "Montant CCP", "= Montant à payer (19)", m["montant_a_payer"], d["ccp"]["montant"])
    ref = re.sub(r"\D", "", d["entete"].get("reference") or "")
    ccp_ref = re.sub(r"\D", "", d["ccp"].get("reference") or "")
    if ref and ccp_ref:
        out.append({"champ": "ccp.reference", "libelle": "Référence CCP", "regle": "contient la référence client",
                    "attendu": ref, "lu": d["ccp"]["reference"], "ok": ref in ccp_ref})

    e = d["entete"]
    du_, au_, lim = _iso(e.get("periode_du")), _iso(e.get("periode_au")), _iso(m.get("date_limite"))
    if du_ and au_:
        out.append({"champ": "entete.periode_au", "libelle": "Période", "regle": "fin > début",
                    "attendu": e["periode_du"], "lu": e["periode_au"], "ok": au_ > du_})
    if au_ and lim:
        out.append({"champ": "montants.date_limite", "libelle": "Date limite", "regle": "date limite > fin de période",
                    "attendu": e["periode_au"], "lu": m["date_limite"], "ok": lim > au_})

    pv = d["photovoltaique"]
    if pv.get("actif"):
        s, i, r = _f(pv["soutirage"]["quantite"]), _f(pv["injection"]["quantite"]), _f(pv["report_precedent"]) or 0
        for k in ("soutirage", "injection"):
            a, n, q = (_f(pv[k][x]) for x in ("ancien", "nouveau", "quantite"))
            if a is not None and n is not None:
                chk(f"photovoltaique.{k}.quantite", f"PV {k}", "qté = nouveau − ancien", n - a, q, tol=0)
        if s is not None and i is not None:
            brut = s - i - r
            chk("photovoltaique.energie_nette", "Énergie nette PV", "max(0, soutirage − injection − report)",
                max(0, brut), pv["energie_nette"], tol=0)
            chk("photovoltaique.excedent_reporte", "Excédent reporté", "|soutirage − injection − report| si négatif",
                abs(brut) if brut < 0 else 0, pv["excedent_reporte"], tol=0)
        rq, rpu = _f(pv["rachat"]["quantite"]), _f(pv["rachat"]["pu"])
        if rq is not None and rpu is not None:
            chk("photovoltaique.rachat.montant", "Excédent racheté", "montant = qté × prix", rq * rpu, pv["rachat"]["montant"])
    return out


_REDONDANTS = {  # contrôle champ → contrôle de rubrique déjà présent
    "electricite.total": "STEG_TOTAL_ELECTRICITE", "gaz.total": "STEG_TOTAL_GAZ",
    "total_conso_services": "STEG_TOTAL_CONSO", "taxes.total": "STEG_TOTAL_TAXES",
    "montants.montant_total": "STEG_MONTANT_TOTAL", "montants.montant_a_payer": "STEG_MONTANT_A_PAYER",
    "entete.periode_au": "STEG_DATES", "montants.date_limite": "STEG_DATES",
}


def redundant_control(c: dict, codes: set) -> bool:
    champ = c["champ"]
    if _REDONDANTS.get(champ) in codes:
        return True
    return champ.endswith(".quantite") and champ.split(".")[0] in ("electricite", "gaz") and (
        "STEG_QUANTITE_INDEX" in codes or "STEG_INDEX_DECROISSANT" in codes)


# ═══════════════════════════════════════════════════════════════════════
# Passerelles vers le reste du pipeline
# ═══════════════════════════════════════════════════════════════════════
_TRANCHE_RE = re.compile(r"^TRANCHE\s*\d*$", re.I)


def _billed(l) -> bool:
    """Ligne réellement facturée : P.U. > 0 (une ligne compteur récapitulative a un P.U. nul ou absent)."""
    pu = _f(l.get("pu"))
    return pu is not None and pu > 0


def compteur_groupes(lignes: list) -> list:
    """Regroupe chaque ligne compteur (index ou n° compteur) avec ses tranches.

    Deux présentations existent sur les factures STEG :
      A. la ligne compteur est elle-même la 1re tranche (P.U. > 0), suivie des autres tranches ;
      B. la ligne compteur récapitule la quantité totale (P.U. nul), suivie de TRANCHE1/2/3.
    Retour : [(i_compteur, [i_tranches])]. Une tranche est une ligne sans index ni compteur,
    de même libellé que le compteur, sans libellé, ou libellée « TRANCHEn ».
    """
    groupes = []
    for i, l in enumerate(lignes):
        if l.get("index_nouveau") is None and l.get("index_ancien") is None and not l.get("compteur"):
            continue
        lib = (l.get("libelle") or "").upper()
        tr = []
        for j in range(i + 1, len(lignes)):
            t = lignes[j]
            tl = (t.get("libelle") or "").upper()
            if t.get("index_nouveau") is not None or t.get("index_ancien") is not None or t.get("compteur"):
                break
            if tl in ("", lib) or _TRANCHE_RE.match(tl):
                tr.append(j)
            else:
                break
        groupes.append((i, tr))
    return groupes


def tranche_total(lignes: list, i: int):
    """Quantité totale relevée sur un compteur, sans jamais compter deux fois la même énergie."""
    head = lignes[i]
    tr = next((t for g, t in compteur_groupes(lignes) if g == i), [])
    q = _f(head.get("quantite"))
    tq = [_f(lignes[j].get("quantite")) for j in tr if _f(lignes[j].get("quantite")) is not None]
    if _billed(head):                       # présentation A : compteur = 1re tranche
        return None if q is None else q + sum(tq)
    return q if q is not None else (sum(tq) if tq else None)   # présentation B : récapitulatif


def lignes_montant(lignes: list) -> list:
    """Lignes dont le montant HT compte dans les totaux : une ligne compteur récapitulative
    (P.U. nul, suivie de tranches) est exclue, pour ne jamais compter deux fois la même énergie."""
    recap = {i for i, tr in compteur_groupes(lignes) if tr and not _billed(lignes[i])}
    return [l for i, l in enumerate(lignes) if i not in recap]


def quantite_facturee(lignes: list) -> Optional[float]:
    """kWh réellement facturés : Σ des lignes à P.U. > 0 (les lignes récapitulatives sont exclues)."""
    q = [_f(l.get("quantite")) for l in lignes if _billed(l) and _f(l.get("quantite")) is not None]
    return sum(q) if q else None


TVA_REDEVANCE_DEFAUT = 19  # % : colonne TVA vide sur une ligne de redevance fixe


def redevance_quantite(d: dict, sec: str, r: dict):
    """Base d'une redevance fixe (électricité ET gaz) : Puissance / Débit × Nbre de mois.
    Montant HT = Puissance / Débit × Nbre de mois × P.U. (jamais qté × P.U.)."""
    mois = _f(r.get("nb_mois"))
    if mois is None:
        return None
    p = _f(r.get("puissance"))
    if p is None:
        p = next((_f(l.get("puissance")) for l in d[sec]["lignes"] if _f(l.get("puissance")) is not None), None)
    return mois * p if p is not None else None


def tva_ligne(l: dict, redevance: bool):
    t = _f(l.get("tva"))
    return TVA_REDEVANCE_DEFAUT if t is None and redevance else t


def steg_items(d: dict) -> list:
    """Lignes facturées (avec montant) au format attendu par le pipeline (description, qty, unit_price, amount, vat_rate)."""
    items = []
    for sec, nom, unite in (("electricite", "Électricité", "kWh"), ("gaz", "Gaz", "m³")):
        for l in lignes_montant(d[sec]["lignes"]):
            if l.get("montant_ht") is not None and l.get("pu") is not None:
                q = l.get("quantite")
                items.append({"description": f"{nom} — {l.get('libelle') or ''}" + (f" ({q} {unite})" if q is not None else ""),
                              "qty": q, "unit_price": l["pu"], "amount": l["montant_ht"], "vat_rate": l.get("tva")})
        for r in d[sec]["redevances"]:
            if r.get("montant_ht") is not None:
                items.append({"description": f"Redevances fixes {nom.lower()} — {r.get('libelle') or ''}",
                              "qty": _clean(redevance_quantite(d, sec, r)), "unit_price": r.get("pu"),
                              "amount": r["montant_ht"], "vat_rate": r.get("tva")})
    for s in d["services"]["lignes"]:
        if s.get("mt_echeance"):
            items.append({"description": f"Services — {s.get('libelle') or ''}", "qty": 1,
                          "unit_price": s["mt_echeance"], "amount": s["mt_echeance"], "vat_rate": s.get("tva")})
    return items


def to_details(d: dict) -> dict:
    """donnees_steg → dictionnaire `details` attendu par steg_rules.check_steg_controls."""
    tx, m, e = d["taxes"], d["montants"], d["entete"]
    index, bases = [], []
    for sec in ("electricite", "gaz"):
        for l, red in [(l, False) for l in lignes_montant(d[sec]["lignes"])] + [(r, True) for r in d[sec]["redevances"]]:
            if _f(l.get("montant_ht")) is not None and tva_ligne(l, red) is not None:
                bases.append([_f(l["montant_ht"]), tva_ligne(l, red)])
    for sec in ("electricite", "gaz"):
        lignes = d[sec]["lignes"]
        for i, _tr in compteur_groupes(lignes):
            l = lignes[i]
            if l.get("index_nouveau") is not None and l.get("index_ancien") is not None:
                index.append({"libelle": f"{l.get('compteur') or ''} {l.get('libelle') or ''}".strip(),
                              "qte": tranche_total(lignes, i), "nouveau": l["index_nouveau"], "ancien": l["index_ancien"]})
    elec_q = quantite_facturee(d["electricite"]["lignes"])

    def ssum(sec):
        v = [_f(r.get("montant_ht")) for r in lignes_montant(d[sec]["lignes"]) + d[sec]["redevances"]
             if _f(r.get("montant_ht")) is not None]
        return round(sum(v), 3) if v else None

    contributions = [tx[k]["total"] for k in ("contribution_cl", "contribution_rtt", "fte_electricite", "fte_gaz")]
    return {
        "gabarit": "STEG", "periode_du": e.get("periode_du"), "periode_au": e.get("periode_au"),
        "date_limite": m.get("date_limite"),
        "total_electricite": d["electricite"]["total"], "total_gaz": d["gaz"]["total"],
        "total_services": d["services"]["total"], "total_conso_services": d["total_conso_services"],
        "contribution_cl": tx["contribution_cl"]["total"], "contribution_rtt": tx["contribution_rtt"]["total"],
        "fte_electricite": tx["fte_electricite"]["total"], "fte_gaz": tx["fte_gaz"]["total"],
        "tva_seule": tx["tva"]["total"], "contributions": round(sum(_f(c) or 0 for c in contributions), 3),
        "total_taxes": tx["total"], "montant_total": m["montant_total"], "arrieres": m["arrieres"],
        "paiements_precedents": m["paiements_precedents"], "montant_a_payer": m["montant_a_payer"],
        "elec_qte": elec_q,
        "type_facture": e.get("type_facture"),
        "fte_prorata": bool(tx.get("fte_prorata")),
        "taxes_detail": {k: dict(tx[k]) for k in ("contribution_cl", "contribution_rtt", "fte_electricite", "fte_gaz", "tva")}, "somme_lignes_elec": ssum("electricite"), "somme_lignes_gaz": ssum("gaz"),
        "bases_tva": bases, "index": index,
    }


def _field(value, engine, confidence=0.99):
    if value is None or value == "":
        return FieldExtractionResult(None, 0.0, engine, "NOT_FOUND")
    return FieldExtractionResult(value, confidence, engine, "FOUND_EXACT",
                                 [SourceEvidence(1, str(value), confidence, None, engine)])


def to_lineage(d: dict, engine: str, confidence: float = 0.99) -> DocumentLineage:
    e, m = d["entete"], d["montants"]
    ref = re.sub(r"\D", "", e.get("reference") or "") or None
    date_ = None
    if e.get("periode_au"):
        y, mo, j = e["periode_au"].split("-")
        date_ = f"{j}/{mo}/{y}"
    f = lambda v: _field(v, engine, confidence)  # noqa: E731
    lineage = DocumentLineage(
        invoice_number=f(ref), seller=f(SELLER), invoice_date=f(date_), subtotal=f(d.get("total_conso_services")),
        tax=f(d["taxes"].get("total")), total=f(m.get("montant_total")), client=f(e.get("client_nom")),
    )
    lineage.items = [{k: f(v) for k, v in it.items()} for it in steg_items(d)]
    return lineage
