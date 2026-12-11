# File: backend/app/api/documents.py
import logging
import os
from typing import List, Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import selectinload
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.auth import get_current_user
from app.core.config import settings
from app.core.database import get_db
from app.pipeline.validation.steg_rules import check_steg_controls, failed_as_warnings, score_controle
from app.pipeline.extraction import steg_layout
from app.models.document import Document
from app.models.extraction import Facture, LigneFacture
from app.models.user import Utilisateur
from app.services.pipeline_service import process_document
from app.services.storage_service import save_upload

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/documents", tags=["Documents & Extraction"])


# ── Schemas ───────────────────────────────────────────────────────────────────

class DocumentOut(BaseModel):
    id: int
    nom_fichier: str
    statut: str
    taille_octets: Optional[int] = None
    type_mime: Optional[str] = None

    class Config:
        from_attributes = True


class LigneFactureOut(BaseModel):
    numero_ligne: Optional[int] = None
    description: Optional[str] = None
    quantite: Optional[float] = None
    prix_unitaire: Optional[float] = None
    montant_ht: Optional[float] = None
    taux_tva: Optional[float] = None
    montant_tva: Optional[float] = None
    montant_ttc: Optional[float] = None
    donnees_brutes: Optional[dict] = None

    class Config:
        from_attributes = True


class FactureOut(BaseModel):
    id: int
    document_id: int
    numero_facture: Optional[str] = None
    date_facture: Optional[str] = None
    vendeur: Optional[str] = None
    client: Optional[str] = None
    iban: Optional[str] = None
    sous_total: Optional[float] = None
    taxe: Optional[float] = None
    vat_rate: Optional[float] = None
    total: Optional[float] = None
    score_confiance: float
    statut_validation: str
    resume_validation: Optional[str] = None
    avertissements: Optional[list] = None
    extracteur_utilise: Optional[str] = None
    temps_traitement_s: Optional[float] = None
    lignes: List[LigneFactureOut] = []
    document_lineage: Optional[dict] = None
    document_consensus: Optional[dict] = None

    # ── Champs traçabilité & Diagnostic ──────────────────────────────────
    engine_used: Optional[str] = None
    engine_used_label: Optional[str] = None
    ocr_engine: Optional[str] = None
    vlm_engine: Optional[str] = None
    endpoint_called: Optional[str] = None
    duration_ms: Optional[float] = None
    financial_report: Optional[dict] = None
    field_confidences: Optional[dict] = None

    class Config:
        from_attributes = True


# ── Routes ────────────────────────────────────────────────────────────────────



@router.get("/engines/status", tags=["Status"])
async def engines_status():
    """
    Retourne la disponibilité réelle de chaque moteur (ping effectif).
    Utilisé par le frontend pour activer/désactiver les boutons moteur.
    """
    import time
    import httpx

    from pathlib import Path
    from dotenv import load_dotenv
    env_file = Path(__file__).resolve().parents[2] / ".env"
    if env_file.exists():
        load_dotenv(env_file, override=True)

    kaggle_ocr_url = os.getenv("KAGGLE_OCR_URL", "").strip()

    async def ping(url: str, timeout: float = 3.0) -> dict:
        """Ping léger — retourne disponibilité + latence."""
        if not url:
            return {"available": False, "latency_ms": None, "reason": "URL non configurée"}
        try:
            t0 = time.time()
            async with httpx.AsyncClient(timeout=timeout) as client:
                r = await client.get(url)
            latency = round((time.time() - t0) * 1000)
            is_ok = 200 <= r.status_code < 400
            return {
                "available": is_ok,
                "latency_ms": latency if is_ok else None,
                "reason": f"HTTP {r.status_code}" if not is_ok else "OK",
            }
        except Exception as e:
            return {"available": False, "latency_ms": None, "reason": str(e)[:100]}

    ppocr_url_to_ping = kaggle_ocr_url if (kaggle_ocr_url.endswith("/ocr") or kaggle_ocr_url.endswith("/health")) else kaggle_ocr_url.rstrip("/") + "/health" if kaggle_ocr_url else ""
    ppocr_status = await ping(ppocr_url_to_ping) if ppocr_url_to_ping else {"available": False, "latency_ms": None, "reason": "Non configuré"}

    is_ppocr_remote = ppocr_status["available"]

    return {
        "ppocr": {
            "available": True,  # Toujours dispo car fallback CPU local automatique
            "mode": "kaggle_gpu" if is_ppocr_remote else "local_cpu",
            "endpoint": kaggle_ocr_url if is_ppocr_remote else "local",
            "latency_ms": ppocr_status.get("latency_ms"),
            "reason": "Kaggle GPU actif" if is_ppocr_remote else ("Mode local CPU" if not kaggle_ocr_url else f"Kaggle hors-ligne ({ppocr_status.get('reason')}), fallback local CPU"),
        },
    }


@router.get("/status/gpu", tags=["Status"])
async def gpu_status():
    """Compatibilité ascendante — redirige vers /engines/status."""
    status_data = await engines_status()
    ppocr = status_data["ppocr"]
    return {
        "online":      ppocr["available"],
        "latency_ms":  ppocr.get("latency_ms"),
        "url":         ppocr.get("endpoint", ""),
        "reason":      ppocr.get("reason", ""),
        "active_mode": "PP-OCRv4 (Kaggle GPU)" if ppocr["available"] else "PP-OCRv4 (CPU local)",
    }

@router.post("/upload", response_model=FactureOut, status_code=status.HTTP_201_CREATED)
async def upload_and_extract(
    file: UploadFile = File(...),
    extractor_type: Optional[str] = Form("ppocr"),
    db: AsyncSession = Depends(get_db),
    current_user: Optional[Utilisateur] = Depends(get_current_user),
):
    """Upload an invoice image and run the full extraction pipeline."""
    extractor_type = (extractor_type or "ppocr").strip().lower()
    if extractor_type != "ppocr":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Moteur inconnu : '{extractor_type}'. Moteur disponible : 'ppocr'.",
        )
    # Validate extension
    ext = os.path.splitext(file.filename or "")[1].lower()
    if ext not in settings.ALLOWED_EXTENSIONS:
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail=f"Extension non supportée: {ext}. Autorisées: {settings.ALLOWED_EXTENSIONS}",
        )

    # Read bytes
    try:
        file_bytes = await file.read()
    except Exception:
        logger.exception("[API] Lecture du fichier impossible")
        raise HTTPException(status_code=500, detail="Lecture du fichier impossible : réessayez l'import.")

    if len(file_bytes) > settings.MAX_FILE_SIZE_MB * 1024 * 1024:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=f"Fichier trop grand (max {settings.MAX_FILE_SIZE_MB} MB)",
        )

    # Save to disk
    try:
        saved_path = save_upload(file_bytes, file.filename or "upload")
    except Exception:
        logger.exception("[API] Enregistrement du fichier impossible")
        raise HTTPException(status_code=500, detail="Enregistrement du fichier impossible sur le serveur.")

    # Create DB record
    doc = Document(
        utilisateur_id=current_user.id if current_user else None,
        nom_fichier=file.filename,
        chemin_fichier=saved_path,
        taille_octets=len(file_bytes),
        type_mime=file.content_type,
        statut="en_traitement",
    )
    db.add(doc)
    await db.commit()
    doc_id = doc.id

    # ── Run pipeline ─────────────────────────────────────────────────────
    try:
        facture = await process_document(db, doc, file_bytes, saved_path, extractor_type=extractor_type)

    except Exception as e:
        import traceback
        tb = traceback.format_exc()
        logger.error(f"[API] Pipeline error: {tb}")
        try:
            from app.core.database import AsyncSessionLocal
            async with AsyncSessionLocal() as err_db:
                doc_db = await err_db.get(Document, doc_id)
                if doc_db:
                    doc_db.statut = "echec"
                    await err_db.commit()
        except Exception:
            pass
        # La trace complète reste dans les logs du serveur, pas dans la réponse
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Lecture de la facture impossible.",
        )

    # ── Enrichir la réponse avec les métadonnées de traçabilité ─────────
    meta = facture.document_consensus or {}
    facture_out = facture

    score_raw = round(facture.score_confiance, 4)
    score_weighted = round(facture.score_confiance * 100, 2)
    score_displayed = f"{score_weighted}%"
    logger.info(f"[SCORER] score_raw={score_raw}, score_weighted={score_weighted}, score_displayed='{score_displayed}'")

    facture_out.__dict__.update({
        "engine_used":       meta.get("engine_used", extractor_type),
        "engine_used_label": meta.get("engine_used_label") or meta.get("engine_used", extractor_type),
        "ocr_engine":        meta.get("ocr_engine"),
        "vlm_engine":        meta.get("vlm_engine"),
        "endpoint_called":   meta.get("endpoint_called"),
        "duration_ms":       meta.get("duration_ms"),
        "financial_report":  meta.get("financial_report"),
        "field_confidences": meta.get("field_confidences"),
    })

    return facture_out


class FactureLineUpdate(BaseModel):
    description: Optional[str] = None
    quantite: Optional[float] = None
    prix_unitaire: Optional[float] = None
    montant_ht: Optional[float] = None


class FactureUpdateRequest(BaseModel):
    numero_facture: Optional[str] = None
    date_facture: Optional[str] = None
    vendeur: Optional[str] = None
    client: Optional[str] = None
    iban: Optional[str] = None
    sous_total: Optional[float] = None
    taxe: Optional[float] = None
    total: Optional[float] = None
    lignes: Optional[List[FactureLineUpdate]] = None
    donnees_steg: Optional[dict] = None  # formulaire STEG complet (facture STEG uniquement)


class StegControlesRequest(BaseModel):
    donnees_steg: dict


def _steg_merge(d: dict) -> dict:
    """Complète un formulaire STEG partiel avec la structure canonique (clés manquantes → None)."""
    base = steg_layout.empty_steg()

    def merge(b, x):
        if isinstance(b, dict) and isinstance(x, dict):
            return {k: merge(b.get(k), x.get(k)) if k in x else b.get(k) for k in set(b) | set(x)}
        return x
    return merge(base, d or {})


def _steg_evaluate(d: dict):
    """Contrôles de rubrique + contrôles champ par champ → (controles, controles_champs, avertissements)."""
    controles = check_steg_controls(steg_layout.to_details(d))
    champs = steg_layout.form_controls(d)
    codes = {c["code"] for c in controles}
    extra = [dict(c, code="STEG_CHAMP_" + c["champ"].upper().replace(".", "_"))
             for c in champs if not c["ok"] and not steg_layout.redundant_control(c, codes)]
    return controles + extra, champs, failed_as_warnings(controles + extra)


def _require_user(current_user: Optional[Utilisateur]) -> Utilisateur:
    if not current_user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentification requise.",
        )
    return current_user


async def _get_accessible_doc(
    db: AsyncSession,
    document_id: int,
    current_user: Optional[Utilisateur],
) -> Document:
    """Récupère un document si public (invité) ou appartenant à l'utilisateur courant."""
    stmt = select(Document).where(Document.id == document_id)
    if current_user and current_user.role != "admin":
        stmt = stmt.where((Document.utilisateur_id == current_user.id) | (Document.utilisateur_id.is_(None)))
    elif not current_user:
        stmt = stmt.where(Document.utilisateur_id.is_(None))
    doc = (await db.execute(stmt)).scalar_one_or_none()
    if not doc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document introuvable")
    return doc


def _attach_facture_meta(facture: Facture) -> Facture:
    meta = facture.document_consensus or {}
    facture.__dict__.update({
        "engine_used":       meta.get("engine_used", facture.extracteur_utilise),
        "engine_used_label": meta.get("engine_used_label") or meta.get("engine_used", facture.extracteur_utilise),
        "ocr_engine":        meta.get("ocr_engine"),
        "vlm_engine":        meta.get("vlm_engine"),
        "endpoint_called":   meta.get("endpoint_called"),
        "duration_ms":       meta.get("duration_ms"),
        "financial_report":  meta.get("financial_report"),
        "field_confidences": meta.get("field_confidences"),
    })
    return facture


@router.get("/steg/config", tags=["Documents & Extraction"])
async def steg_config():
    """Libellés configurables du formulaire STEG (section photovoltaïque : app/config/steg_pv.json)."""
    return {"pv": steg_layout.pv_config(), "vide": steg_layout.empty_steg(), "ligne_vide": steg_layout.empty_line()}


@router.post("/steg/controles", tags=["Documents & Extraction"])
async def steg_controles(payload: StegControlesRequest):
    """Contrôles de la facture STEG pour le formulaire Split-Screen (badges rouges en direct)."""
    d = _steg_merge(payload.donnees_steg)
    controles, champs, warnings = _steg_evaluate(d)
    return {"controles": controles, "controles_champs": champs, "anomalies": len(warnings)}


@router.get("/stats", tags=["Dashboard"])
async def get_dashboard_stats(
    db: AsyncSession = Depends(get_db),
    current_user: Optional[Utilisateur] = Depends(get_current_user),
):
    """Retourne les KPIs réels et les dernières factures d'énergie depuis PostgreSQL."""
    stmt = (
        select(Facture, Document)
        .join(Document, Facture.document_id == Document.id)
        .order_by(Facture.created_at.desc())
    )
    if current_user and current_user.role != "admin":
        stmt = stmt.where((Document.utilisateur_id == current_user.id) | (Document.utilisateur_id.is_(None)))
    elif not current_user:
        stmt = stmt.where(Document.utilisateur_id.is_(None))

    rows = (await db.execute(stmt)).all()
    total_factures = len(rows)
    valides = sum(1 for f, _ in rows if f.statut_validation == "valide")
    anomalies = total_factures - valides
    taux_validation = round((valides / total_factures) * 100, 1) if total_factures else 0.0
    avg_time = round(
        sum(float(f.temps_traitement_s or 0) for f, _ in rows) / total_factures, 2
    ) if total_factures else 0.0
    avg_conf = round(
        sum(float(f.score_confiance or 0) * 100 for f, _ in rows) / total_factures, 1
    ) if total_factures else 0.0

    engines = {"PP-OCRv4": total_factures}

    # Tableau du dashboard : toutes les factures (plafond de sécurité à 100)
    recent = []
    for f, d in rows[:100]:
        eng = f.extracteur_utilise or "PP-OCRv4"
        recent.append({
            "facture_id": f.id,
            "document_id": d.id,
            "nom_fichier": d.nom_fichier,
            "numero_facture": f.numero_facture or f"DOC-{d.id}",
            "vendeur": f.vendeur or "Fournisseur non identifié",
            "date_facture": f.date_facture or (f.created_at.strftime("%Y-%m-%d") if f.created_at else "—"),
            "sous_total": float(f.sous_total) if f.sous_total is not None else None,
            "taxe": float(f.taxe) if f.taxe is not None else None,
            "total": float(f.total) if f.total is not None else None,
            "extracteur": eng,
            "statut_validation": f.statut_validation,
            "score_confiance": round(float(f.score_confiance or 0) * 100, 1),
            "nb_anomalies": len(f.avertissements or []),
        })

    return {
        "total_factures": total_factures,
        "valides": valides,
        "anomalies": anomalies,
        "taux_validation": taux_validation,
        "temps_moyen_s": avg_time,
        "score_moyen_pct": avg_conf,
        "engines": engines,
        "recent": recent,
    }


@router.get("/", response_model=List[DocumentOut])
async def list_documents(
    db: AsyncSession = Depends(get_db),
    current_user: Optional[Utilisateur] = Depends(get_current_user),
):
    """List all documents for the current user."""
    user = _require_user(current_user)
    result = await db.execute(
        select(Document)
        .where(Document.utilisateur_id == user.id)
        .order_by(Document.created_at.desc())
    )
    return result.scalars().all()


@router.get("/{document_id}/facture", response_model=FactureOut)
async def get_facture(
    document_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: Optional[Utilisateur] = Depends(get_current_user),
):
    """Get the extracted invoice for a specific document."""
    await _get_accessible_doc(db, document_id, current_user)

    facture_result = await db.execute(
        select(Facture).options(selectinload(Facture.lignes)).where(Facture.document_id == document_id)
    )
    facture = facture_result.scalar_one_or_none()
    if not facture:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Facture non encore extraite")

    return _attach_facture_meta(facture)


@router.put("/{document_id}/facture", response_model=FactureOut)
async def update_facture(
    document_id: int,
    payload: FactureUpdateRequest,
    db: AsyncSession = Depends(get_db),
    current_user: Optional[Utilisateur] = Depends(get_current_user),
):
    """Met à jour les champs corrigés depuis le Split-Screen et revalide la cohérence financière."""
    await _get_accessible_doc(db, document_id, current_user)

    facture_result = await db.execute(
        select(Facture).options(selectinload(Facture.lignes)).where(Facture.document_id == document_id)
    )
    facture = facture_result.scalar_one_or_none()
    if not facture:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Facture introuvable")

    for field in ("numero_facture", "date_facture", "vendeur", "client", "iban", "sous_total", "taxe", "total"):
        val = getattr(payload, field)
        if val is not None:
            setattr(facture, field, val)

    steg_d = _steg_merge(payload.donnees_steg) if payload.donnees_steg is not None else None
    if steg_d is not None:
        # Le formulaire STEG est la source : en-tête, totaux et lignes en découlent
        e, m = steg_d["entete"], steg_d["montants"]
        facture.numero_facture = "".join(ch for ch in str(e.get("reference") or "") if ch.isdigit()) or facture.numero_facture
        if e.get("client_nom"):
            facture.client = e["client_nom"]
        for attr, val in (("sous_total", steg_d.get("total_conso_services")), ("taxe", steg_d["taxes"].get("total")),
                          ("total", m.get("montant_total"))):
            if val not in (None, ""):
                setattr(facture, attr, float(val))
        if e.get("periode_au"):
            y, mo, j = str(e["periode_au"])[:10].split("-")
            facture.date_facture = f"{j}/{mo}/{y}"
        payload.lignes = [FactureLineUpdate(description=it["description"], quantite=it["qty"],
                                            prix_unitaire=it["unit_price"], montant_ht=it["amount"])
                          for it in steg_layout.steg_items(steg_d)]

    if payload.lignes is not None:
        facture.lignes.clear()
        for idx, item in enumerate(payload.lignes, start=1):
            facture.lignes.append(
                LigneFacture(
                    facture_id=facture.id,
                    numero_ligne=idx,
                    description=item.description,
                    quantite=item.quantite,
                    prix_unitaire=item.prix_unitaire,
                    montant_ht=item.montant_ht,
                    valide=True,
                )
            )

    # Recalculer la cohérence financière (lignes + HT + TVA = TTC)
    warnings = []
    steg_summary = None
    est_steg = steg_d is not None or bool(((facture.document_consensus or {}).get("financial_report") or {}).get("steg"))
    for idx, line in enumerate(facture.lignes):
        if est_steg and (line.description or "").startswith("Redevances fixes"):
            continue  # HT = Puissance / Débit × mois × P.U. : contrôlé par les règles STEG
        if line.quantite is not None and line.prix_unitaire is not None and line.montant_ht is not None:
            expected_line = round(float(line.quantite) * float(line.prix_unitaire), 3)
            actual_line = float(line.montant_ht)
            if abs(actual_line - expected_line) > 0.05:
                warnings.append({
                    "severity": "CRITICAL",
                    "code": "INVALID_LINE_TOTAL",
                    "field": "montant_ht",
                    "row_index": idx,
                    "message": f"Erreur calcul ligne {idx + 1}: {float(line.quantite)} * {float(line.prix_unitaire)} != {actual_line}",
                })

    ht = float(facture.sous_total) if facture.sous_total is not None else None
    tva = float(facture.taxe) if facture.taxe is not None else 0.0
    ttc = float(facture.total) if facture.total is not None else None

    line_amounts = [float(l.montant_ht) for l in facture.lignes if l.montant_ht is not None]
    if ht is not None and line_amounts:
        lines_sum = round(sum(line_amounts), 3)
        if abs(ht - lines_sum) > 0.05:
            warnings.append({
                "severity": "CRITICAL",
                "code": "INVALID_SUBTOTAL",
                "field": "sous_total",
                "row_index": None,
                "message": f"Sous-total déclaré ({ht}) != Somme des lignes ({lines_sum})",
            })

    delta = None
    if ht is not None and ttc is not None:
        delta = round(abs((ht + tva) - ttc), 3)
        if delta > 0.05:
            warnings.append({
                "severity": "CRITICAL",
                "code": "INVALID_TOTAL",
                "field": "total",
                "row_index": None,
                "message": f"Total déclaré ({ttc}) != Sous-total + Taxes ({round(ht + tva, 3)})",
            })

    # Facture STEG : les rubriques (6) à (19) ne sont pas éditables ici ; une anomalie
    # détectée à l'extraction (ex. montant à payer faux) reste donc signalée.
    consensus = dict(facture.document_consensus or {})
    fin = dict(consensus.get("financial_report") or {})
    steg = fin.get("steg")
    if steg_d is not None:
        # Facture STEG : les contrôles de rubrique remplacent les 3 contrôles génériques (mêmes règles)
        controles, champs, steg_warn = _steg_evaluate(steg_d)
        warnings = [w for w in warnings if w["code"] == "INVALID_LINE_TOTAL"] + steg_warn
        fin["steg"] = {**(steg or {}), "controles": controles, "controles_champs": champs, "donnees": steg_d,
                       "montants": {**((steg or {}).get("montants") or {}), **steg_layout.to_details(steg_d)}}
        consensus["financial_report"] = fin
        facture.document_consensus = consensus  # nouvel objet → SQLAlchemy détecte la modification JSONB
        n_ok = sum(1 for c in controles if c["ok"])
        n_ver = sum(1 for c in controles if c["ok"] is not None)
        steg_summary = f"Contrôles STEG : {n_ok}/{n_ver} conformes"
        base = fin.get("score_extraction")
        if base is None:
            base = float(facture.score_confiance) if facture.score_confiance is not None else None
            fin["score_extraction"] = base
        generic_ko = len({w["code"] for w in warnings if w["code"].startswith("INVALID_")})
        facture.score_confiance = score_controle(base, controles, generic_ko)
    elif steg:
        warnings += failed_as_warnings(steg.get("controles") or [])

    if not warnings:
        facture.statut_validation = "valide"
        facture.avertissements = []
        delta_msg = f" (Δ = {delta:.2f})" if delta is not None else ""
        facture.resume_validation = (f"Validation manuelle Split-Screen : {steg_summary}." if steg_summary
                                     else f"Validation manuelle Split-Screen : Cohérence confirmée{delta_msg}.")
    else:
        facture.statut_validation = "a_verifier"
        facture.avertissements = warnings
        facture.resume_validation = f"Anomalie(s) détectée(s) après édition ({len(warnings)} alerte(s))."

    await db.commit()
    refreshed = (await db.execute(
        select(Facture).options(selectinload(Facture.lignes)).where(Facture.id == facture.id)
    )).scalar_one()
    return _attach_facture_meta(refreshed)


@router.get("/{document_id}/preview", tags=["Documents & Extraction"])
async def preview_document_image(
    document_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: Optional[Utilisateur] = Depends(get_current_user),
):
    """Retourne un aperçu image (PNG/JPEG) du document original (convertit le PDF si besoin)."""
    doc = await _get_accessible_doc(db, document_id, current_user)
    if not doc.chemin_fichier or not os.path.exists(doc.chemin_fichier):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Fichier source introuvable")

    with open(doc.chemin_fichier, "rb") as f:
        raw_bytes = f.read()

    from app.pipeline.pdf_converter import is_pdf, convert_pdf_to_image_bytes
    if is_pdf(doc.chemin_fichier) or is_pdf(raw_bytes):
        png_bytes = convert_pdf_to_image_bytes(raw_bytes, dpi=150)
        return Response(content=png_bytes, media_type="image/png")

    media = doc.type_mime if (doc.type_mime and doc.type_mime.startswith("image/")) else "image/png"
    return Response(content=raw_bytes, media_type=media)


@router.delete("/{document_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_document(
    document_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: Optional[Utilisateur] = Depends(get_current_user),
):
    """Delete a document and its extracted data."""
    user = _require_user(current_user)
    result = await db.execute(
        select(Document).where(Document.id == document_id, Document.utilisateur_id == user.id)
    )
    doc = result.scalar_one_or_none()
    if not doc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document introuvable")

    from app.services.storage_service import delete_file
    if doc.chemin_fichier:
        delete_file(doc.chemin_fichier)

    await db.delete(doc)
    await db.commit()
