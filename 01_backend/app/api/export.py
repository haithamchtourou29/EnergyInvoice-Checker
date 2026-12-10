# File: backend/app/api/export.py
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
import csv, io, json
from typing import Optional

from app.api.auth import get_current_user
from app.core.database import get_db
from app.models.document import Document
from app.models.extraction import Facture, LigneFacture
from app.models.user import Utilisateur

router = APIRouter(prefix="/export", tags=["Export"])


async def _get_exportable_facture(
    db: AsyncSession,
    document_id: int,
    current_user: Optional[Utilisateur],
) -> tuple[Facture, list[LigneFacture]]:
    """Vérifie l'accès au document et charge la facture et ses lignes."""
    stmt = select(Document).where(Document.id == document_id)
    if current_user and current_user.role != "admin":
        stmt = stmt.where((Document.utilisateur_id == current_user.id) | (Document.utilisateur_id.is_(None)))
    elif not current_user:
        stmt = stmt.where(Document.utilisateur_id.is_(None))
    doc_result = await db.execute(stmt)
    if not doc_result.scalar_one_or_none():
        raise HTTPException(status_code=404, detail="Document introuvable")

    facture_result = await db.execute(select(Facture).where(Facture.document_id == document_id))
    facture = facture_result.scalar_one_or_none()
    if not facture:
        raise HTTPException(status_code=404, detail="Facture non extraite")

    lignes_result = await db.execute(
        select(LigneFacture).where(LigneFacture.facture_id == facture.id).order_by(LigneFacture.numero_ligne)
    )
    return facture, lignes_result.scalars().all()


@router.get("/{document_id}/csv")
async def export_csv(
    document_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: Optional[Utilisateur] = Depends(get_current_user),
):
    """Export facture lines as CSV."""
    _, lignes = await _get_exportable_facture(db, document_id, current_user)

    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(["#", "Description", "Quantité", "Prix Unitaire", "Montant HT", "TVA %", "Montant TVA", "Montant TTC"])
    for l in lignes:
        writer.writerow([l.numero_ligne, l.description, l.quantite, l.prix_unitaire,
                         l.montant_ht, l.taux_tva, l.montant_tva, l.montant_ttc])

    return StreamingResponse(
        io.BytesIO(output.getvalue().encode("utf-8-sig")),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f"attachment; filename=facture_{document_id}.csv"},
    )


@router.get("/{document_id}/excel")
async def export_excel(
    document_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: Optional[Utilisateur] = Depends(get_current_user),
):
    """Export facture lines as Excel (.xlsx)."""
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill, Alignment

    _, lignes = await _get_exportable_facture(db, document_id, current_user)

    wb = Workbook()
    ws = wb.active
    ws.title = f"Facture_{document_id}"

    # En-têtes
    headers = ["#", "Description", "Quantité", "Prix Unitaire", "Montant HT", "TVA %", "Montant TVA", "Montant TTC"]
    ws.append(headers)

    # Style en-tête
    header_fill = PatternFill(start_color="1F4E79", end_color="1F4E79", fill_type="solid")
    header_font = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
    for col_idx in range(1, len(headers) + 1):
        cell = ws.cell(row=1, column=col_idx)
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal="center", vertical="center")

    for l in lignes:
        ws.append([
            l.numero_ligne,
            l.description or "",
            float(l.quantite) if l.quantite is not None else "",
            float(l.prix_unitaire) if l.prix_unitaire is not None else "",
            float(l.montant_ht) if l.montant_ht is not None else "",
            float(l.taux_tva) if l.taux_tva is not None else "",
            float(l.montant_tva) if l.montant_tva is not None else "",
            float(l.montant_ttc) if l.montant_ttc is not None else "",
        ])

    # Auto-adjust column widths
    for col in ws.columns:
        max_len = max(len(str(cell.value or '')) for cell in col)
        col_letter = col[0].column_letter
        ws.column_dimensions[col_letter].width = max(max_len + 3, 12)

    excel_file = io.BytesIO()
    wb.save(excel_file)
    excel_file.seek(0)

    return StreamingResponse(
        excel_file,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f"attachment; filename=facture_{document_id}.xlsx"},
    )


@router.get("/{document_id}/json")
async def export_json(
    document_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: Optional[Utilisateur] = Depends(get_current_user),
):
    """Export full facture as JSON."""
    facture, _ = await _get_exportable_facture(db, document_id, current_user)

    data = {
        "numero_facture": facture.numero_facture,
        "date_facture": facture.date_facture,
        "vendeur": facture.vendeur,
        "client": facture.client,
        "iban": facture.iban,
        "sous_total": float(facture.sous_total) if facture.sous_total is not None else None,
        "taxe": float(facture.taxe) if facture.taxe is not None else None,
        "total": float(facture.total) if facture.total is not None else None,
        "score_confiance": float(facture.score_confiance),
        "statut_validation": facture.statut_validation,
        "avertissements": facture.avertissements or [],
    }
    return StreamingResponse(
        io.BytesIO(json.dumps(data, ensure_ascii=False, indent=2).encode("utf-8")),
        media_type="application/json",
        headers={"Content-Disposition": f"attachment; filename=facture_{document_id}.json"},
    )
