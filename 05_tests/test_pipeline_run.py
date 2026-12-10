"""Execute process_document (ppocr) directement, sans passer par l'API.

Utilise la facture reelle 03_data/energy_invoices/fac_001_steg_vec.pdf
(process_document gere la conversion PDF -> image en interne).
Le Document cree en base est supprime a la fin (la Facture suit par
ON DELETE CASCADE). Le PDF source n'est jamais modifie ni supprime.
"""
import asyncio
import os
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
BACKEND_DIR = PROJECT_ROOT / "01_backend"
sys.path.insert(0, str(BACKEND_DIR))

pdf_path = PROJECT_ROOT / "03_data" / "energy_invoices" / "fac_001_steg_vec.pdf"

with open(pdf_path, "rb") as f:
    pdf_bytes = f.read()

env_file = BACKEND_DIR / ".env"
if env_file.exists():
    with open(env_file) as f:
        for line in f:
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                os.environ[k.strip()] = v.strip().strip("\"'")

from sqlalchemy import delete

from app.core.database import AsyncSessionLocal
from app.models.document import Document
from app.services.pipeline_service import process_document

async def test():
    doc_id = None
    try:
        async with AsyncSessionLocal() as db:
            doc = Document(
                nom_fichier="fac_001_steg_vec.pdf",
                chemin_fichier=str(pdf_path),
                type_mime="application/pdf",
                statut="en_traitement",
            )
            db.add(doc)
            # commit (et non flush) : process_document persiste la Facture
            # dans une session separee qui doit voir le Document.
            await db.commit()
            doc_id = doc.id
            print(f"Testing process_document with PPOCR (document_id={doc_id})...")
            try:
                res = await process_document(db, doc, pdf_bytes, str(pdf_path), extractor_type="ppocr")
                print("SUCCESS PPOCR:", res.id, res.score_confiance)
                print("Lineage present:", res.document_lineage is not None)
                print("Consensus present:", res.document_consensus is not None)
            except Exception as e:
                print("ERROR PPOCR:", e)
                import traceback; traceback.print_exc()
    finally:
        if doc_id is not None:
            # Suppression de la ligne uniquement (pas du fichier : c'est le PDF du dataset)
            async with AsyncSessionLocal() as cleanup_db:
                await cleanup_db.execute(delete(Document).where(Document.id == doc_id))
                await cleanup_db.commit()
            print(f"Cleanup: document_id={doc_id} supprime de la base.")

if __name__ == "__main__":
    asyncio.run(test())
