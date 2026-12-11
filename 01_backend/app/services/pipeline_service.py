# File: backend/app/services/pipeline_service.py
"""
Service intermédiaire : orchestre le pipeline via EngineRouter.
Délègue au pipeline PP-OCR (PPOCRPipeline).
Persiste les résultats dans Neon PostgreSQL.
"""
import re
import time
from dataclasses import asdict
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.document import Document
from app.models.extraction import Facture, LigneFacture
from app.pipeline.validation import header_matches
from app.pipeline.engines.engine_router import EngineRouter
from app.pipeline.engines.base import ExtractionResult


def _to_str(val) -> str | None:
    """Convertit n'importe quelle valeur (dict, list, int, etc.) en str valide ou None pour PostgreSQL."""
    if val is None:
        return None
    if isinstance(val, str):
        s = val.strip()
        return s if s and s.lower() not in ("none", "null", "undefined") else None
    if isinstance(val, dict):
        for k in ("name", "description", "designation", "value", "company", "text", "label"):
            if k in val and val[k] and str(val[k]).strip().lower() not in ("none", "null"):
                return _to_str(val[k])
        meaningful = {str(k): v for k, v in val.items() if v is not None and str(v).strip().lower() not in ("none", "null")}
        if not meaningful:
            return None
        return ", ".join(f"{k}: {v}" for k, v in meaningful.items())
    if isinstance(val, (list, tuple)):
        items = [_to_str(x) for x in val if _to_str(x)]
        return ", ".join(items) if items else None
    s = str(val).strip()
    return s if s and s.lower() not in ("none", "null", "undefined") else None


def _to_json_safe(obj):
    """Garantit qu'un objet est 100% sérialisable en JSON pour PostgreSQL JSONB."""
    import json
    if obj is None:
        return None
    try:
        json.dumps(obj)
        return obj
    except (TypeError, OverflowError):
        if hasattr(obj, "__dict__"):
            return _to_json_safe(obj.__dict__)
        if isinstance(obj, dict):
            return {str(k): _to_json_safe(v) for k, v in obj.items()}
        if isinstance(obj, (list, tuple, set)):
            return [_to_json_safe(x) for x in obj]
        return str(obj)


async def process_document(
    db: AsyncSession,
    document: Document,
    image_bytes: bytes,
    image_path: str,
    extractor_type: str = "ppocr",
) -> Facture:
    """Point d'entrée principal : orchestre extraction + persistance DB.

    Args:
        extractor_type: "ppocr" — le moteur exécuté.

    Raises:
        Exception: toute autre erreur de pipeline.
    """
    start_total = time.perf_counter()

    # ── Écriture fichier sur disque ─────────────────────────────────────
    tmp_path = Path(image_path)
    if not tmp_path.exists():
        tmp_path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path.write_bytes(image_bytes)

    # ── Sélection et exécution du pipeline ─────────────────────────────
    pipeline = EngineRouter.get_pipeline(extractor_type)
    result: ExtractionResult = await pipeline.run(str(tmp_path), image_bytes)

    elapsed = round(time.perf_counter() - start_total, 2)

    # ── Log traçabilité ─────────────────────────────────────────────────
    _log_result(result, elapsed)

    # ── Persistance DB ──────────────────────────────────────────────────
    from app.core.database import AsyncSessionLocal

    async with AsyncSessionLocal() as fresh_db:
        lineage = result.lineage
        lineage_dict = None
        if lineage:
            try:
                lineage_dict = asdict(lineage)
            except Exception:
                lineage_dict = None

        facture = Facture(
            document_id=document.id,
            numero_facture=_to_str(result.invoice_number),
            date_facture=_to_str(result.invoice_date),
            vendeur=_to_str(result.seller),
            client=_to_str(result.client),
            iban=_to_str(result.iban),
            sous_total=_to_float(result.subtotal),
            taxe=_to_float(result.tax),
            remise=None,
            total=_to_float(result.total),
            score_confiance=result.confidence,
            statut_validation=_to_str(result.validation_status) or "a_verifier",
            resume_validation=_to_str(result.validation_summary),
            avertissements=_to_json_safe(result.warnings),
            extracteur_utilise=_to_str(result.engine_used_label),
            temps_traitement_s=elapsed,
            document_lineage=_to_json_safe(lineage_dict),
            document_consensus=_to_json_safe({
                "engine_used": result.engine_used,
                "engine_used_label": result.engine_used_label,
                "ocr_engine": result.ocr_engine,
                "vlm_engine": result.vlm_engine,
                "endpoint_called": result.endpoint_called,
                "duration_ms": result.duration_ms,
                "financial_report": getattr(result, "financial_report", {}),
                "field_confidences": getattr(result, "field_confidences", {}),
            }),
        )
        fresh_db.add(facture)
        try:
            await fresh_db.flush()
        except Exception as flush_err:
            import traceback
            print(f"\n{'!'*60}", flush=True)
            print(f"DB FLUSH ERROR: {type(flush_err).__name__}: {flush_err}", flush=True)
            print(f"Document ID: {document.id}", flush=True)
            print(f"Facture data: numero={_to_str(result.invoice_number)}, "
                  f"total={_to_float(result.total)}, "
                  f"confidence={result.confidence}", flush=True)
            print(traceback.format_exc(), flush=True)
            print(f"{'!'*60}\n", flush=True)
            raise

        # ── Persistance des lignes produits ─────────────────────────────
        for idx, row in enumerate(result.items):
            # row est un dict {col: FieldExtractionResult}
            def get_cell(r, *keywords):
                """Cherche la valeur de cellule par mots-clés dans les clés du row."""
                for kw in keywords:
                    for key, cell in r.items():
                        clean_key = str(key).lower().replace("é", "e").replace("è", "e").replace("à", "a")
                        clean_kw = kw.lower().replace("é", "e").replace("è", "e").replace("à", "a")
                        if header_matches(clean_key, clean_kw):  # « pu » ≠ « puissance »
                            return cell.value if hasattr(cell, 'value') else cell
                return None

            description = _to_str(get_cell(row, "description", "designation", "item", "article",
                                   "البيان", "الوصف", "produit", "prestation", "fourniture", "libelle"))
            quantite = _to_float(get_cell(row, "qty", "quantity", "quantite", "الكمية", "qte", "qt"))
            prix_unitaire = _to_float(get_cell(row, "unit price", "prix unitaire", "price",
                                                "سعر الوحدة", "prix", "p.u", "pu", "p.u ht", "pu ht"))
            montant_ht = _to_float(get_cell(row, "net worth", "net amount", "montant ht",
                                             "المبلغ", "amount", "total ht", "total net"))
            taux_tva = _to_float(get_cell(row, "vat", "tva", "الضريبة"))
            montant_tva = None
            if montant_ht and taux_tva:
                montant_tva = round(montant_ht * taux_tva / 100.0, 3)
            montant_ttc = _to_float(get_cell(row, "gross worth", "montant ttc", "total ttc",
                                              "الاجمالي", "المجموع"))
            if montant_ttc is None and montant_ht and montant_tva is not None:
                montant_ttc = round(montant_ht + montant_tva, 3)

            donnees_brutes = {}
            for col, cell in row.items():
                val = cell.value if hasattr(cell, 'value') else cell
                eng = cell.source_engine if hasattr(cell, 'source_engine') else result.engine_used
                donnees_brutes[str(col)] = {"value": _to_json_safe(val), "engine": str(eng)}

            fresh_db.add(LigneFacture(
                facture_id=facture.id,
                numero_ligne=idx + 1,
                description=description,
                quantite=quantite,
                prix_unitaire=prix_unitaire,
                montant_ht=montant_ht,
                taux_tva=taux_tva,
                montant_tva=montant_tva,
                montant_ttc=montant_ttc,
                donnees_brutes=_to_json_safe(donnees_brutes),
                valide=True,
            ))

        # Mise à jour statut document
        doc_db = await fresh_db.get(Document, document.id)
        if doc_db:
            doc_db.statut = "traite"

        await fresh_db.commit()

        # Re-fetch avec lignes chargées (eager loading) sur la session fraîche (évite l'InterfaceError connection closed)
        res = await fresh_db.execute(
            select(Facture).options(selectinload(Facture.lignes)).where(Facture.id == facture.id)
        )
        return res.scalar_one()


def _log_result(result: ExtractionResult, elapsed: float):
    """Log de traçabilité complet pour chaque extraction."""
    sep = "=" * 55
    print(f"\n{sep}", flush=True)
    print(f"EXTRACTION TERMINÉE — {elapsed:.2f}s", flush=True)
    print(f"  Moteur exécuté : {result.engine_used_label}", flush=True)
    print(f"  OCR            : {result.ocr_engine}", flush=True)
    print(f"  VLM            : {result.vlm_engine or 'N/A'}", flush=True)
    print(f"  Endpoint       : {result.endpoint_called}", flush=True)
    print(f"  Durée pipeline : {result.duration_ms}ms", flush=True)
    print(f"  Confiance      : {result.confidence:.2%}", flush=True)
    print(f"  Statut         : {result.validation_status}", flush=True)
    print(f"  N° Facture     : {result.invoice_number}", flush=True)
    print(f"  Lignes items   : {len(result.items)}", flush=True)
    print(sep, flush=True)


def _to_float(val) -> float | None:
    if val is None or str(val).strip() in ["", "None", "null"]:
        return None
    if isinstance(val, (int, float)):
        return float(val)
    s = str(val).strip().replace("\xa0", "").replace(" ", "")
    s = re.sub(r"[^\d.,\-]", "", s)
    if not s:
        return None
    if "." in s and "," in s:
        s = s.replace(",", "") if s.rfind(".") > s.rfind(",") else s.replace(".", "").replace(",", ".")
    elif "," in s:
        parts = s.split(",")
        s = s.replace(",", "") if len(parts[-1]) == 3 else s.replace(",", ".")
    try:
        return float(s)
    except ValueError:
        return None

