# File: backend/app/pipeline/engines/ppocr_pipeline.py
"""
Pipeline PP-OCR pur :
  Image → PaddleOCR (Kaggle GPU ou local CPU) → InvoiceExtractor → Validation → ExtractionResult

Ce pipeline utilise des règles regex, dictionnaires et positions géométriques.
Aucun VLM n'est invoqué. Transparent pour l'utilisateur.
"""
import logging
import re
import os
import time
import tempfile
from pathlib import Path

from app.pipeline.engines.base import ExtractionResult
from app.pipeline.pdf_converter import resolve_image
from app.pipeline.ocr.paddle_engine import PaddleOCREngine, is_remote_mode
from app.pipeline.extraction.invoice_extractor import InvoiceExtractor
from app.pipeline.extraction.steg_extractor import read_pdf_text, is_steg_invoice, extract_steg
from app.pipeline.extraction import steg_layout
from app.pipeline.validation import FinancialReconciliator
from app.pipeline.validation.steg_rules import check_steg_controls, failed_as_warnings, score_controle

logger = logging.getLogger(__name__)


class PPOCRPipeline:
    """Pipeline complet PP-OCR : OCR → extraction → validation."""

    async def run(self, image_path: str, image_bytes: bytes) -> ExtractionResult:
        t0 = time.perf_counter()

        # ── 0a. Facture réelle STEG : lecture directe de la couche texte ──
        # Exacte et instantanée ; tout autre document suit le chemin OCR.
        steg_details = None
        steg_donnees = None
        lineage = None
        if image_bytes[:5] == b"%PDF-" or str(image_path).lower().endswith(".pdf"):
            pdf_text = read_pdf_text(image_path)
            if is_steg_invoice(pdf_text):
                lineage, steg_details = extract_steg(pdf_text)
                steg_donnees = self._steg_pdf_form(image_path, pdf_text, lineage)
                if steg_donnees:
                    # Règles communes : quantités, P.U. des taxes et index issus du formulaire
                    steg_details = {**steg_details, **{k: v for k, v in steg_layout.to_details(steg_donnees).items()
                                                       if v not in (None, [], {})}}

        if lineage is not None:
            ocr_rows = []
            ocr_engine_name = "Couche texte PDF (gabarit STEG)"
            endpoint = "local (sans OCR)"
        else:
            lineage, ocr_rows, ocr_engine_name, endpoint = await self._run_ocr(image_path, image_bytes)
            # ── 0b. Image d'une facture STEG : même gabarit, appliqué aux positions OCR ──
            words = steg_layout.ocr_rows_to_words(ocr_rows)
            if steg_layout.looks_like_steg(words):
                try:
                    steg_donnees = steg_layout.parse_steg(words, source="ocr")
                    confs = [float(r.get("confidence") or 0) for r in ocr_rows if r.get("confidence") is not None]
                    conf = round(sum(confs) / len(confs), 3) if confs else 0.9
                    lineage = steg_layout.to_lineage(steg_donnees, ocr_engine_name, confidence=conf)
                    steg_details = steg_layout.to_details(steg_donnees)
                    logger.info("[PPOCR-PIPELINE] Gabarit STEG appliqué au texte OCR")
                except Exception as e:  # le chemin générique reste disponible
                    logger.warning(f"[PPOCR-PIPELINE] Gabarit STEG OCR non applicable : {e}")
                    steg_donnees = None

        return self._finalize(lineage, ocr_rows, ocr_engine_name, endpoint, t0, steg_details, steg_donnees)

    @staticmethod
    def _steg_pdf_form(path: str, pdf_text: str, lineage):
        """Tous les champs du formulaire STEG depuis la couche texte (positions)."""
        try:
            d = steg_layout.parse_steg(steg_layout.read_pdf_words(path), source="pdf_texte")
        except Exception as e:
            logger.warning(f"[PPOCR-PIPELINE] Formulaire STEG (positions) indisponible : {e}")
            return None
        # Nom + adresse : l'ordre logique du texte (arabe / latin) est plus fiable que les positions
        lines = [l.strip() for l in pdf_text.splitlines() if l.strip()]
        for i, line in enumerate(lines[:-1]):
            if "Référence" in line:
                nom, _, adresse = lines[i + 1].partition(",")
                d["entete"]["client_nom"] = (lineage.client.value if lineage and lineage.client.value else nom.strip()) or None
                suite = lines[i + 2] if i + 2 < len(lines) else ""
                if suite and not re.search(r"pannage|District|FACTURE|[\u0600-\u06FF]", suite):
                    adresse = f"{adresse.strip()}, {re.sub(r'(?<=[A-Z])s$', '', suite)}" if adresse.strip() else suite
                d["entete"]["client_adresse"] = adresse.strip(" ,") or d["entete"]["client_adresse"]
                break
        return d

    async def _run_ocr(self, image_path: str, image_bytes: bytes):
        """Chemin standard : PDF → image → PaddleOCR → InvoiceExtractor."""
        # ── 0. Conversion PDF → Image (si nécessaire) ─────────────────────
        effective_bytes, source_hint = resolve_image(image_path, image_bytes)
        if source_hint == "pdf":
            # Écrire l'image PNG convertie dans un fichier temporaire pour l'OCR
            with tempfile.NamedTemporaryFile(
                suffix=".png", delete=False, dir=Path(image_path).parent
            ) as tmp:
                tmp.write(effective_bytes)
                effective_path = tmp.name
            logger.info(
                f"[PPOCR-PIPELINE] PDF converti -> image temporaire: {effective_path}"
            )
        else:
            effective_path = image_path

        # ── 1. OCR + 2. Extraction ────────────────────────────────────────
        # Le PNG temporaire (PDF converti) est supprimé dans tous les cas ;
        # le fichier uploadé d'origine (Document.chemin_fichier) est conservé.
        try:
            ocr_engine = PaddleOCREngine()
            ocr_rows = await ocr_engine.extract_async(effective_path)
            extractor = InvoiceExtractor()
            lineage = extractor.extract_from_rows(ocr_rows, effective_path)
        finally:
            if source_hint == "pdf":
                try:
                    os.remove(effective_path)
                except OSError as e:
                    logger.warning(f"[PPOCR-PIPELINE] Suppression tmp impossible: {e}")

        # Déterminer le mode OCR réellement utilisé
        kaggle_url = os.getenv("KAGGLE_OCR_URL", "").strip()
        if is_remote_mode() and kaggle_url:
            ocr_engine_name = "PaddleOCR-Kaggle"
            endpoint = kaggle_url
        else:
            ocr_engine_name = "PaddleOCR-Local"
            endpoint = "localhost (CPU)"

        logger.info(f"[PPOCR-PIPELINE] OCR terminé: {len(ocr_rows)} rows via {ocr_engine_name}")
        return lineage, ocr_rows, ocr_engine_name, endpoint

    def _finalize(self, lineage, ocr_rows, ocr_engine_name, endpoint, t0, steg_details=None,
                  steg_donnees=None) -> ExtractionResult:
        # ── 3. Validation financière & Scoring ────────────────────────────
        def get_val(field_name: str):
            f = getattr(lineage, field_name, None)
            return f.value if f else None

        flat_dict = {
            "invoice_number": get_val("invoice_number"),
            "invoice_date": get_val("invoice_date"),
            "seller": get_val("seller"),
            "client": get_val("client"),
            "buyer": get_val("client"),
            "iban": get_val("iban"),
            "subtotal": get_val("subtotal"),
            "tax": get_val("tax"),
            "vat_rate": get_val("vat_rate"),
            "total": get_val("total"),
            "items": [
                {col: cell.value for col, cell in row.items()}
                for row in lineage.items
            ],
            "table": {
                "rows": [
                    {col: cell.value for col, cell in row.items()}
                    for row in lineage.items
                ]
            },
        }
        if steg_details:
            flat_dict["steg"] = steg_details
        reconciliator = FinancialReconciliator(tolerance=0.05)
        reconciled = reconciliator.reconcile_invoice(flat_dict)

        # ── Tracing des scores (Exigence Problem 3) ───────────────────────
        from app.pipeline.validation.weighted_scorer import WeightedScorer
        scorer = WeightedScorer(tolerance=0.05)
        w_res = scorer.compute(flat_dict)

        raw_score = w_res.global_score
        weighted_score = w_res.global_score_pct
        api_score = round(raw_score, 4)
        displayed_score = f"{weighted_score:.1f}%"

        logger.info(
            f"[SCORER-TRACE] raw_score={raw_score:.4f}, "
            f"weighted_score={weighted_score:.2f}%, "
            f"api_score={api_score}, "
            f"displayed_score='{displayed_score}'"
        )

        field_confidences = {
            "invoice_number": lineage.invoice_number.confidence if lineage.invoice_number.value else 0.0,
            "seller": lineage.seller.confidence if lineage.seller.value else 0.0,
            "buyer": lineage.client.confidence if lineage.client.value else 0.0,
            "items": w_res.items_precision,
            "summary": 0.95 if (get_val("subtotal") and get_val("total")) else 0.0,
            "iban": lineage.iban.confidence if lineage.iban.value else 0.0,
        }

        fin_report = reconciled.get("strict_export", {}).get("totals", {})
        if not fin_report:
            fin_report = {
                "subtotal_from_items": flat_dict.get("subtotal"),
                "subtotal_from_summary": flat_dict.get("subtotal"),
                "difference": 0.0,
                "valid": True,
            }

        # ── 4. Contrôles propres aux factures STEG (rubriques (6) à (19)) ──
        warnings = list(reconciled.get("validation_warnings", []))
        summary = reconciled.get("validation_summary")
        financial_failed = reconciled.get("financial_validation") == "FAILED"
        controls = []
        if steg_details:
            # Redevances fixes STEG : HT = Puissance / Débit × mois × P.U., contrôlé par les règles STEG ;
            # le contrôle générique qté × P.U. ne s'y applique pas.
            warnings = [w for w in warnings if not is_redevance_line_warning(w, flat_dict.get("items") or [])]
            financial_failed = any(w.get("code") in GENERIC_FINANCIAL for w in warnings)
            controls = check_steg_controls(steg_details)
            if steg_donnees:
                # contrôles champ par champ (qté = nouveau − ancien, HT = qté × P.U., CCP, PV…)
                codes = {c["code"] for c in controls}
                controls += [dict(c, code="STEG_CHAMP_" + c["champ"].upper().replace(".", "_"))
                             for c in steg_layout.form_controls(steg_donnees)
                             if not c["ok"] and not steg_layout.redundant_control(c, codes)]
            steg_failed = failed_as_warnings(controls)
            warnings += steg_failed
            financial_failed = financial_failed or bool(steg_failed)
            n_ok = sum(1 for c in controls if c["ok"])
            n_ver = sum(1 for c in controls if c["ok"] is not None)
            summary = (f"{summary or ''} Contrôles STEG : {n_ok}/{n_ver} conformes"
                       + (f", {len(steg_failed)} anomalie(s)." if steg_failed else ".")).strip()
            fin_report = {**fin_report, "steg": {
                "controles": controls,
                "details": {k: steg_details.get(k) for k in ("elec_qte", "taxes_detail", "index", "bases_tva",
                                                              "somme_lignes_elec", "somme_lignes_gaz")},
                "montants": {k: steg_details.get(k) for k in (
                    "total_electricite", "total_gaz", "total_services", "total_conso_services",
                    "contribution_cl", "contribution_rtt", "fte_electricite", "fte_gaz", "tva_seule",
                    "total_taxes", "montant_total", "arrieres", "paiements_precedents", "montant_a_payer",
                    "periode_du", "periode_au", "date_limite")},
                "donnees": steg_donnees,
                "controles_champs": steg_layout.form_controls(steg_donnees) if steg_donnees else [],
            }}

        # Score affiché : jamais 100 % avec des anomalies (score × conformes / vérifiables)
        generic_ko = len({w.get("code") for w in warnings if w.get("code") in GENERIC_FINANCIAL})
        score_extraction = api_score
        if controls:
            api_score = score_controle(api_score, controls, generic_ko)
        elif generic_ko:
            api_score = round(api_score * (len(GENERIC_FINANCIAL) - generic_ko) / len(GENERIC_FINANCIAL), 3)
        fin_report = {**fin_report, "score_extraction": score_extraction}

        elapsed_ms = round((time.perf_counter() - t0) * 1000, 1)

        logger.info(
            f"[PPOCR-PIPELINE] Terminé en {elapsed_ms}ms | "
            f"engine={ocr_engine_name} | confidence={api_score}"
        )

        return ExtractionResult(
            engine_used="ppocr",
            engine_used_label="PP-OCRv4 (PaddleOCR) · gabarit STEG" if steg_details else "PP-OCRv4 (PaddleOCR)",
            ocr_engine=ocr_engine_name,
            vlm_engine=None,
            endpoint_called=endpoint,
            duration_ms=elapsed_ms,
            invoice_number=get_val("invoice_number"),
            invoice_date=get_val("invoice_date"),
            seller=get_val("seller"),
            client=get_val("client"),
            iban=get_val("iban"),
            subtotal=get_val("subtotal"),
            tax=get_val("tax"),
            vat_rate=get_val("vat_rate"),
            total=get_val("total"),
            items=lineage.items,
            confidence=api_score,
            validation_status="valide" if (api_score >= 0.90 and not financial_failed) else "a_verifier",
            validation_summary=summary,
            warnings=warnings,
            financial_report=fin_report,
            field_confidences=field_confidences,
            lineage=lineage,
            raw_json=flat_dict,
        )



GENERIC_FINANCIAL = ("INVALID_LINE_TOTAL", "INVALID_SUBTOTAL", "INVALID_TOTAL")


def is_redevance_line_warning(w: dict, items: list) -> bool:
    """INVALID_LINE_TOTAL sur une ligne « Redevances fixes » d'une facture STEG."""
    if w.get("code") != "INVALID_LINE_TOTAL":
        return False
    i = w.get("row_index")
    if not isinstance(i, int) or not (0 <= i < len(items)):
        return False
    return str(items[i].get("description") or "").startswith("Redevances fixes")
